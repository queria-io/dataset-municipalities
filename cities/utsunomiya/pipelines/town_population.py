"""宇都宮市「町丁別人口」のダウンロード。

宇都宮市オープンデータカタログ（CKAN）の、次の 3 つのデータセット（CSV）を取り込む。

- 「町丁別人口」: 月末ごとに 1 ファイル（令和 4 年 4 月末から）。
- 「町丁別人口（過去3月末現在）」: 各年の 3 月末ごとに 1 ファイル（平成 24 年から）。
  どちらも 1 行が 1 町丁で、列は年月日・地区名・町名・世帯数・男・女・合計。市や地区の合計の行は無い。
  平成 25〜27 年の 3 月末のファイルには合計の列が無いので、男と女の和を人口にする。
- 「住民基本台帳人口」: 全市の月ごとの世帯数・総人口・男・女（1 ファイル）。市の行にする。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧は CKAN の API のファイルの名前から作り、取り込むファイルの年月日が時点と同じことを確かめる。
取得のたびに、各データセットのライセンスとポータルの利用規約の表示を確かめる。
"""

import calendar
import csv
import http.client
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

CATALOG = "https://catalog.city.utsunomiya.tochigi.jp"
TERMS_URL = "https://data.city.utsunomiya.tochigi.jp/terms/"
# ポータルの利用規約に書かれていること
TERMS_SENTENCE = "公共データ利用規約(第1.0版)(PDL1.0)が適用されています"
LICENSE_ID = "cc-by"

MONTHLY = "chouchoubetsujinkou"
PAST = "chouchoubetsujinkoukako3gatsumatsugenzai"
CITY_TOTAL = "juuminkihondaichoujinkou"

CITY_CODE = "09201"
CITY_NAME = "宇都宮市"
ROW_CITY = "市"
ROW_TOWN = "町丁"

REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

_TOWN_FILENAME = "town_population.ndjson"
_SOURCE_FILENAME = "source.ndjson"

# 見出し（NFKC、空白を除く）。世帯の列の名前は年で違う
_HEAD = (["年月日"], ["地区名"], ["町名"], ["世帯数[世帯]", "世帯[世帯]"], ["男[人]"], ["女[人]"])
_TOTAL_HEAD = "合計[人]"
_CITY_HEAD = ["年", "月", "世帯数[世帯]", "総人口[人]", "男[人]", "女[人]"]

# 合計の列が無い時点。人口は男と女の和にする。表に無い時点で列が無い、または表の時点に列があるときは止まる
WITHOUT_TOTAL_COLUMN: set[date] = {date(2013, 3, 31), date(2014, 3, 31), date(2015, 3, 31)}

# 町丁の行ではない余計な行（時点 -> セルの並び）。読み飛ばす。行が原典に無いときは止まる
SKIP_ROWS: dict[date, list[tuple[str, ...]]] = {
    # 2016 年 3 月末は、年月日だけがある行が 1 行ある
    date(2016, 3, 31): [("2016/3/31", "", "", "", "", "", "")],
}

# 町丁の名前の外字（私用領域の文字）-> 直した名前（時点ごと、地区と名前）。行が原典に無いときは止まる
NAME_CORRECTIONS: dict[date, dict[tuple[str, str], str]] = {
    # 2019 年 3 月末の瑞穂野地区の平塚町は、「塚」が外字（U+E92E）。ほかの時点のファイルは「塚」
    date(2019, 3, 31): {("瑞穂野", "平\ue92e町"): "平塚町"},
}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。前のリクエストから REQUEST_INTERVAL 秒以上空ける。失敗や途中で切れた応答は取り直す。"""
    global _next_request
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=300, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


# ---- ライセンスと時点の一覧 ----


def _compact(value: str) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _check_terms(html: str) -> None:
    text = _compact(unescape(re.sub(r"<[^>]+>", "", html)))
    if _compact(TERMS_SENTENCE) not in text:
        raise RuntimeError(f"{TERMS_URL}: 利用規約に想定した文が見つかりません: {TERMS_SENTENCE}")


def _package(dataset: str) -> list[dict]:
    """データセットのファイル。ライセンスが CC BY でなければ止まる。"""
    body = json.loads(_get(f"{CATALOG}/api/3/action/package_show?id={dataset}").decode("utf-8"))
    if not body.get("success"):
        raise RuntimeError(f"CKAN の API が失敗しました: {dataset}: {body.get('error')!r}")
    result = body["result"]
    if result.get("license_id") != LICENSE_ID:
        raise RuntimeError(f"{dataset}: ライセンスが {LICENSE_ID} ではありません: {result.get('license_id')!r}")
    if not result.get("resources"):
        raise RuntimeError(f"{dataset}: ファイルがありません")
    return result["resources"]


def _resource_date(name: str) -> date:
    """ファイルの名前（「町丁別人口（令和8年11月末）」）の月末の日付。"""
    match = re.search(r"(令和|平成)(元|\d+)年(\d{1,2})月末", _compact(name))
    if not match:
        raise ValueError(f"ファイルの名前から時点が読めません: {name!r}")
    era, number, month = match.group(1), match.group(2), int(match.group(3))
    year = {"平成": 1988, "令和": 2018}[era] + (1 if number == "元" else int(number))
    return date(year, month, calendar.monthrange(year, month)[1])


def listing(monthly: list[dict], past: list[dict]) -> dict[date, list[dict]]:
    """時点ごとのファイル。同じ時点が両方のデータセットにあるときは「町丁別人口」を使う。"""
    found: dict[date, list[dict]] = {}
    for dataset, resources in ((PAST, past), (MONTHLY, monthly)):
        of_dataset: dict[date, list[dict]] = {}
        for resource in resources:
            as_of = _resource_date(resource["name"])
            item = {"url": resource["url"], "page": f"{CATALOG}/dataset/{dataset}"}
            of_dataset.setdefault(as_of, []).append(item)
        found.update(of_dataset)
    return found


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。
    全時点の取得は CI の時間とディスクを使いすぎるため。"""
    points = sorted(points)
    selected = set()
    for year in range(points[0].year, points[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(points, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    selected.add(points[-1])
    return sorted(selected)


def _one(files: dict[date, list[dict]], as_of: date) -> dict:
    items = files[as_of]
    if len(items) != 1:
        raise RuntimeError(f"{as_of}: 同じ時点のファイルが {len(items)} 件あります: {[i['url'] for i in items]}")
    return items[0]


# ---- CSV の読み取り ----


def _csv_rows(data: bytes, url: str) -> list[list[str]]:
    """UTF-8 か CP932 の、カンマかタブ区切り。セルがすべて空の行は除く。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    if text.lstrip().startswith("<"):
        raise ValueError(f"{url}: CSV ではなく HTML です")
    delimiter = "\t" if "\t" in text.split("\n", 1)[0] else ","
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    return [row for row in rows if any(_compact(cell) for cell in row)]


def _number(value: str, where: str) -> int:
    text = _compact(value)
    if not re.fullmatch(r"\d{1,3}(,\d{3})+|\d+", text):
        raise ValueError(f"{where}: 数値として読めないセルです: {value!r}")
    return int(text.replace(",", ""))


def _name(value: str, where: str) -> str:
    """町丁の名前。空白を除き、数字を半角にそろえる（NFKC）。外字や制御文字があれば止まる。"""
    name = _compact(value)
    if not name or any(unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf") for ch in name):
        raise ValueError(f"{where}: 名前が空か、読めない文字があります: {name!r}")
    return name


def _row(as_of: date, order: int, row_type: str, name: str, values: tuple, url: str) -> dict:
    household, total, male, female = (str(v) for v in values)
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": row_type,
        "street_address": name,
        "household_total": household,
        "population_total": total,
        "population_male": male,
        "population_female": female,
        "source_url": url,
    }


def parse_towns(as_of: date, url: str, data: bytes) -> list[dict]:
    """町丁の行。row_order は市の行の次（2）から。"""
    rows = _csv_rows(data, url)
    head = [_compact(cell) for cell in rows[0]]
    columns = 6 if as_of in WITHOUT_TOTAL_COLUMN else 7
    if (
        len(head) != columns
        or any(label not in expected for label, expected in zip(head, _HEAD))
        or (columns == 7 and head[6] != _TOTAL_HEAD)
    ):
        raise ValueError(f"{url}: 見出しが想定と違います: {head}")
    skip = list(SKIP_ROWS.get(as_of, []))
    corrections = dict(NAME_CORRECTIONS.get(as_of, {}))
    found: list[dict] = []
    for row in rows[1:]:
        cells = tuple(_compact(cell) for cell in row)
        if cells in skip:
            skip.remove(cells)
            continue
        where = f"{url}: {row}"
        if len(row) != columns:
            raise ValueError(f"{where}: 列の数が違います")
        match = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", cells[0])
        if not match or date(*map(int, match.groups())) != as_of:
            raise ValueError(f"{where}: 年月日が時点（{as_of}）と違います")
        district, raw_name = cells[1], cells[2]
        if not district:
            raise ValueError(f"{where}: 地区名がありません")
        name = _name(corrections.pop((district, raw_name), raw_name), where)
        household, male, female = (_number(row[i], where) for i in (3, 4, 5))
        total = male + female if columns == 6 else _number(row[6], where)
        found.append(_row(as_of, len(found) + 2, ROW_TOWN, name, (household, total, male, female), url))
    if skip or corrections:
        raise ValueError(f"{url}: 読み飛ばす行・直す名前が原典にありません: {skip} {corrections}")
    if not found:
        raise ValueError(f"{url}: 町丁の行がありません")
    return found


def parse_city(url: str, data: bytes) -> dict[date, tuple[int, int, int, int]]:
    """全市の月末ごとの（世帯数, 総人口, 男, 女）。"""
    rows = _csv_rows(data, url)
    head = [_compact(cell) for cell in rows[0]]
    if head != _CITY_HEAD:
        raise ValueError(f"{url}: 見出しが想定と違います: {head}")
    found: dict[date, tuple[int, int, int, int]] = {}
    for row in rows[1:]:
        where = f"{url}: {row}"
        if len(row) != len(_CITY_HEAD):
            raise ValueError(f"{where}: 列の数が違います")
        year, month = int(_compact(row[0])), int(_compact(row[1]))
        as_of = date(year, month, calendar.monthrange(year, month)[1])
        if as_of in found:
            raise ValueError(f"{where}: 同じ月の行が 2 つあります")
        # 値の無い先の月の行は持たない
        if not any(_compact(cell) for cell in row[2:]):
            continue
        found[as_of] = tuple(_number(cell, where) for cell in row[2:])
    return found


# ---- ダウンロード ----


def _cache_path(cache: Path, url: str) -> Path:
    resource = re.search(r"/resource/([0-9a-f-]+)/", url)
    if not resource:
        raise ValueError(f"想定外の URL です: {url}")
    return cache / f"{resource.group(1)}.csv"


def _fetch(cache: Path, url: str, refresh: bool) -> tuple[bytes, str]:
    """ファイルの中身と取得の状態。CSV として読めたものだけをキャッシュに置く。"""
    path = _cache_path(cache, url)
    if path.exists() and not refresh:
        return path.read_bytes(), "cached"
    data = _get(url)
    _csv_rows(data, url)
    path.write_bytes(data)
    return data, "downloaded"


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取得元は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    _check_terms(_get(TERMS_URL).decode("utf-8"))
    files = listing(_package(MONTHLY), _package(PAST))
    selected = _select_points(files)
    logger.info(f"  population points: {len(selected)} ({selected[0]} - {selected[-1]})")

    city_resources = _package(CITY_TOTAL)
    if len(city_resources) != 1:
        raise RuntimeError(f"{CITY_TOTAL}: ファイルが 1 つではありません: {len(city_resources)}")
    city_url = city_resources[0]["url"]
    city_data, city_status = _fetch(cache, city_url, refresh=True)
    city = parse_city(city_url, city_data)

    fetched_at = datetime.now(UTC).isoformat()
    refresh_from = selected[-1].year - REFRESH_YEARS + 1
    rows: list[dict] = []
    entries: list[dict] = []

    def entry(kind, as_of, page, url, status, count):
        return {
            "kind": kind,
            "as_of_date": as_of.isoformat(),
            "page": page,
            "url": url,
            "fetched_at": fetched_at,
            "status": status,
            "row_count": count,
        }

    for as_of in selected:
        item = _one(files, as_of)
        data, status = _fetch(cache, item["url"], refresh=as_of.year >= refresh_from)
        towns = parse_towns(as_of, item["url"], data)
        if as_of not in city:
            raise ValueError(f"{as_of}: 住民基本台帳人口の全市の値がありません")
        rows.append(_row(as_of, 1, ROW_CITY, "", city[as_of], city_url))
        rows += towns
        entries.append(entry("town", as_of, item["page"], item["url"], status, len(towns)))
        entries.append(entry("city", as_of, f"{CATALOG}/dataset/{CITY_TOTAL}", city_url, city_status, 1))
        logger.info(f"  {as_of}: {len(towns)} towns")
    _write(dest / _TOWN_FILENAME, rows)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(rows)} rows / {len(selected)} points")
