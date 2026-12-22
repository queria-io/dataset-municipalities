"""富山市「町丁別人口・世帯集計表」「町丁別・年齢別人口」のダウンロード。

富山市オープンデータ（CKAN。クリエイティブ・コモンズ表示 4.0 国際ライセンス）の、通称町丁ごとの人口・世帯数と年齢別人口を取り込む。

- 「富山市町丁別人口・世帯集計表（年）」: 年ごとのデータセットに、各月末の Excel が 1 つずつある（平成 26 年 1 月末から）。
  シートは、地区（旧市町村の区域ごとの小学校区など）ごとに通称町名の行が並び、その後ろに地区の合計の行（「＊総曲輪計＊」）がある。
  地域（富山・大沢野・大山・八尾・婦中・山田・細入）の合計の行は地域の最後の地区の後ろに、総合計の行は最後にある。
- 「町丁別・年齢別人口（富山地域）.xlsx」「町丁別・年齢別人口（大沢野・大山・八尾・婦中・山田・細入地域）.xlsx」: 各年度末（3 月末）の
  Excel。富山地域は 2 ファイル（その 1・その 2）に分かれ、ほかの地域は 1 ファイル。通称町名ごとに、0〜100 歳・101 歳以上・合計の
  103 行のブロックが縦に並び、地区・地域・総合計のブロックも同じ形で入っている。
  世帯数が 6 世帯以下の町丁と、それと関連して公表されない町丁は、年齢ごとの値が「×」（秘匿）で、合計の行だけに値がある。
- PDF 版と、「公称別・町丁別 人口・世帯集計表」（公称町名の単位で、通称町名の表と町丁の区切りが違う）は取り込まない。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧は、CKAN の API から作る。取り込む時点のシートは、中の日付が時点と同じことを確かめる。
"""

import calendar
import http.client
import io
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://opdt.city.toyama.lg.jp"
API = SITE + "/api/3/action/package_search"
TERMS_URL = SITE + "/pages/terms"
SEARCH_QUERY = "町丁"
LICENSE_ID = "cc-by"
# 利用規約に、表示 4.0 国際ライセンスで利用できると書かれていること
TERMS_SENTENCES = (
    "クリエイティブ・コモンズ・ライセンス",
    "表示4.0",
    "https://creativecommons.org/licenses/by/4.0/",
)

CITY_CODE = "16201"
CITY_NAME = "富山市"

# データセットの題名（API の title）
POPULATION_TITLE = "富山市町丁別人口・世帯集計表"
AGE_TITLES = {
    "町丁別・年齢別人口（富山地域）.xlsx": "富山地域",
    "町丁別・年齢別人口（大沢野・大山・八尾・婦中・山田・細入地域）.xlsx": "その他",
}
AGE_TITLES = {unicodedata.normalize("NFKC", k): v for k, v in AGE_TITLES.items()}

REFRESH_YEARS = 2
WORKERS = 3
REQUEST_INTERVAL = 1.0
RETRIES = 5

ROW_CITY = "市"
ROW_AREA = "地域"
ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
# 年齢の行: 0〜100 歳と 101 歳以上（原典の「101～」）
MAX_AGE = 100
AGE_LAYOUT: list[tuple[str, int, int | None]] = [
    (f"{age}歳", age, age) for age in range(MAX_AGE + 1)
] + [(f"{MAX_AGE + 1}歳以上", MAX_AGE + 1, None)]

_ERA_START = {"令和": 2018, "平成": 1988}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"

# 年齢別人口で、値が秘匿（x）のセルの書き方（NFKC・小文字にしたあと）
_SUPPRESSED = {"x", "×"}

# 世帯数・人口のシートにある、町丁の行でも合計の行でもない行 -> その時点・内容（7 列、空白を除いて NFKC にそろえたもの）。
# 読み飛ばす。表の行が原典に無いとき、または表に無い余計な行があるときは止まる
POPULATION_SKIP_ROWS: dict[date, list[tuple[str, ...]]] = {
    # 2023 年 12 月末は、最後の総合計の行の後に、値がすべて 0 で名前の無い行が 11 行ある
    date(2023, 12, 31): [("0", "0", "0", "0", "0", "0", "0")]
    + [("", "", "0", "0", "0", "0", "0")] * 10,
    # 2025 年 12 月末は、最初の行が見出しの続き（「世帯数（日＋外）」）で、最後に、1 つ目の総合計の行（町丁の和と一致する）と
    # 値が違う 2 つ目の総合計の行がある（世帯数 +41、男 +112、女 +76、計 +188。原因は原典に書かれていない）
    date(2025, 12, 31): [
        ("", "", "町名", "世帯数(日+外)", "男(日+外)", "女(日+外)", "計(日+外)"),
        ("", "", "*総合計*", "188153", "196289", "205335", "401624"),
    ],
}

# 年齢別人口の合計の行の名前（空白を除いて NFKC にそろえたもの）の書き間違い -> 直した名前（時点ごと）。
# 表の行が原典に無いときは止まる
AGE_LABEL_CORRECTIONS: dict[date, dict[str, str]] = {
    # 2008 年 3 月末の宮川地区の合計の行だけ、名前の「計」が抜けている
    date(2008, 3, 31): {"*宮川地区*": "*宮川地区計*"},
}

# 年齢別人口で、1 歳ごとの人口の和が合計の行と合わない行 -> 時点・（行の種類, 名前）・（和 - 合計の行）の男・女・計。
# 原典のまま取り込む。差が表と違う、または一致したときは止まる
AGE_SUM_DIFFERENCES: dict[date, dict[tuple[str, str], tuple[int, int, int]]] = {
    # 2022 年 3 月末の富山地域の合計の行だけ、男の 1 歳ごとの和が合計より 1 大きい
    date(2022, 3, 31): {(ROW_AREA, "富山地域"): (1, 0, 1)},
}

# 年齢別人口で、総数も秘匿（x）の町丁 -> 時点・町丁の名前。総数も NULL で取り込む。表に無い町丁の総数が秘匿のとき、
# 表の町丁の総数が秘匿でないときは止まる
AGE_TOTAL_SUPPRESSED: dict[date, set[str]] = {
    # 2020 年 3 月末の 2 町丁は、注記（総数は公表する）に反して総数も秘匿
    date(2020, 3, 31): {"大双嶺", "山田鍋谷"},
}

# 年齢別人口で、同じ地区に同じ名前のブロックが 2 つある町丁 -> 時点・（地区, 町丁）。2 つとも取り込む（ちょうど 2 つでなければ止まる）
AGE_DUPLICATE_TOWNS: dict[date, list[tuple[str, str]]] = {
    # 2005 年 3 月末の広田地区の上冨居新町は、年齢が秘匿された 4 人のブロックと、430 人のブロックがある
    date(2005, 3, 31): [("広田", "上冨居新町")],
}

# 世帯数・人口の時点のうち、リソースが世帯数・人口の表ではないもの（2020 年 3 月末は外国人住民の人数の表）。
# 年齢別人口との突き合わせをしない。世帯数・人口の表になったときは止まる
POPULATION_WRONG_FILES: set[date] = {date(2020, 3, 31)}

# 年齢別人口のデータセットの時点（リソースの名前）と、シートの日付が違う点 -> シートの日付。シートの日付を取り込む
# （平成 17 年はリソースが「4 月 1 日現在」、シートは「3 月末」）。違いが無くなったときは止まる
AGE_LABEL_DATES: dict[date, date] = {date(2005, 4, 1): date(2005, 3, 31)}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_rate_lock = threading.Lock()
_next_request = 0.0


def _wait_turn() -> None:
    """リクエストを始める間隔を REQUEST_INTERVAL 秒以上空ける（スレッドをまたいで）。"""
    global _next_request
    with _rate_lock:
        now = time.monotonic()
        start = max(now, _next_request)
        _next_request = start + REQUEST_INTERVAL
    if start > now:
        time.sleep(start - now)


def _get(url: str) -> bytes:
    """URL の中身。Content-Length より短ければ失敗にする。"""
    _wait_turn()
    with urlopen(
        Request(url, headers={"User-Agent": USER_AGENT}),
        timeout=300,
        context=_context(),
    ) as resp:
        body = resp.read()
        length = resp.headers.get("Content-Length")
    if length is not None and len(body) != int(length):
        raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
    return body


def _get_retrying(url: str) -> bytes:
    """API は、ときどき 500 を返すので、取り直す。"""
    for attempt in range(RETRIES):
        try:
            return _get(url)
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(
        r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value))
    )


def _number(value) -> str:
    """数値のセルを整数の文字列にする。空欄は空文字（NULL）。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return str(int(value))
    text = _compact(value).replace(",", "")
    if text == "":
        return ""
    if not re.fullmatch(r"\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return str(int(float(text)))


def _required(value, where: str) -> int:
    text = _number(value)
    if text == "":
        raise ValueError(f"{where}: 空欄です")
    return int(text)


def _name(value) -> str:
    """町丁・地区・地域の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。外字や制御文字があれば止める。"""
    name = _compact(value)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(
                f"名前に読めない文字があります: {name!r} U+{ord(ch):04X}"
            )
    return name


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, number: str) -> int:
    return _ERA_START[era] + (1 if number == "元" else int(number))


_LABEL = re.compile(r"(令和|平成)(元|\d+)年(\d{1,2})月(?:(\d{1,2})日|末)(?:現在)?")


def _label_date(value) -> date | None:
    """「令和8年11月末」「平成17年4月1日現在」の日付（月末か、書かれた日）。日付でなければ None。"""
    match = _LABEL.fullmatch(_compact(value))
    if not match:
        return None
    year = _era_year(match.group(1), match.group(2))
    month = int(match.group(3))
    if match.group(4):
        return date(year, month, int(match.group(4)))
    return _month_end(year, month)


# ---- Excel ----


def _sheet_rows(data: bytes) -> list[list]:
    """先頭のシートの行。"""
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return [list(row) + [None] * 8 for row in book.worksheets[0].iter_rows(values_only=True)]
    finally:
        book.close()


def _blank(row: list) -> bool:
    return all(_compact(cell) == "" for cell in row)


def _sheet_date(rows: list[list], where: str) -> date:
    """2 行目のどこかにある日付（「令和8年11月末」）。1 つだけであること。"""
    found = [d for cell in rows[1] if (d := _label_date(cell)) is not None]
    if len(found) != 1:
        raise ValueError(f"{where}: シートの日付が読めません: {rows[1][:8]!r}")
    return found[0]


def _check_head(rows: list[list], title: str, labels: dict[int, set[str]], where: str) -> None:
    """題名と見出しの文字を確かめる（列の位置が動いたら止まる）。"""
    if len(rows) < 4 or _compact(rows[0][0]) != _compact(title):
        raise ValueError(f"{where}: 題名が「{title}」ではありません: {rows[0][:1]!r}")
    for index, expected in labels.items():
        if _compact(rows[2][index]) not in expected:
            raise ValueError(
                f"{where}: 見出しが想定と違います（{index} 列目が {expected}）: {rows[2][:8]!r}"
            )


# ---- 時点の一覧（CKAN） ----


def _api_packages() -> list[dict]:
    """「町丁」で見つかるデータセット。"""
    packages: list[dict] = []
    start = 0
    while True:
        query = urlencode({"q": SEARCH_QUERY, "rows": 100, "start": start})
        body = json.loads(_get_retrying(f"{API}?{query}").decode("utf-8"))
        if not body.get("success"):
            raise RuntimeError(f"CKAN の API が失敗しました: {body.get('error')!r}")
        result = body["result"]
        packages += result["results"]
        start += len(result["results"])
        if not result["results"] or start >= result["count"]:
            return packages


def _check_terms(html: str) -> None:
    """利用規約のページに、表示 4.0 国際ライセンスの文があること。"""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", unescape(re.sub(r"<[^>]+>", "", html))))
    missing = [s for s in TERMS_SENTENCES if re.sub(r"\s+", "", s) not in text]
    if missing:
        raise RuntimeError(
            f"{TERMS_URL}: 利用規約に想定した文が見つかりません: {missing}"
        )


def _resource_date(name: str) -> date | None:
    """リソースの名前（「町丁別人口・世帯集計表（令和８年１１月末現在）」）の日付。"""
    match = re.search(r"(令和|平成)(元|\d+)年(\d{1,2})月(?:(\d{1,2})日|末)", unicodedata.normalize("NFKC", name))
    if not match:
        return None
    return _label_date(match.group(0))


def _check_package(package: dict) -> None:
    if package.get("license_id") != LICENSE_ID:
        raise RuntimeError(
            f"{package['name']}: ライセンスが {LICENSE_ID} ではありません: {package.get('license_id')!r}"
        )
    if package.get("private") or package.get("state") != "active":
        raise RuntimeError(f"{package['name']}: 公開されていません")


def _file(package: dict, resource: dict) -> dict:
    return {
        "url": resource["url"],
        "page": f"{SITE}/dataset/{package['name']}",
        "name": resource["name"],
    }


def listing(packages: list[dict]) -> tuple[dict[date, list[dict]], dict[date, list[dict]]]:
    """時点 -> ファイル。世帯数・人口は時点ごとに 1 ファイル、年齢別人口は 3 ファイル（富山地域その 1・その 2、ほかの地域）。

    取り込む対象のデータセットは、API の license_id が cc-by であること（違えば止まる）。同じ時点が複数あるときは、
    取り込む時点で決められないので、_one が止める。"""
    population: dict[date, list[dict]] = {}
    age: dict[date, list[dict]] = {}
    for package in packages:
        title = _compact(package.get("title"))
        is_population = title.startswith(_compact(POPULATION_TITLE))
        age_group = AGE_TITLES.get(title)
        if not is_population and age_group is None:
            continue
        _check_package(package)
        for resource in package["resources"]:
            if resource.get("format", "").upper() != "XLSX":
                continue
            as_of = _resource_date(resource["name"])
            if as_of is None:
                raise RuntimeError(f"{package['name']}: 日付が読めません: {resource['name']!r}")
            item = _file(package, resource)
            if is_population:
                population.setdefault(as_of, []).append(item)
            else:
                part = "その他"
                if age_group == "富山地域":
                    match = re.search(r"その(\d)", unicodedata.normalize("NFKC", resource["name"]))
                    if not match:
                        raise RuntimeError(f"{package['name']}: その 1・その 2 の区別が読めません: {resource['name']!r}")
                    part = f"富山地域{match.group(1)}"
                age.setdefault(as_of, []).append(item | {"part": part})
    return population, age


AGE_PARTS = ["富山地域1", "富山地域2", "その他"]


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。
    推計では1月1日に最も近い時点しか使わず、全時点の取得は CI の時間とディスクを使いすぎるため。"""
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


def _age_files(files: dict[date, list[dict]], as_of: date) -> list[dict]:
    """年齢別人口の時点のファイル（富山地域その 1・その 2・ほかの地域の順）。"""
    items = files[as_of]
    parts = sorted(item["part"] for item in items)
    if sorted(parts) != sorted(AGE_PARTS):
        raise RuntimeError(f"{as_of}: 年齢別人口のファイルが 3 つそろいません: {parts}")
    return sorted(items, key=lambda item: AGE_PARTS.index(item["part"]))


# ---- 行の読み取りと階層 ----


def _classify(code, area, name, where: str) -> tuple[str, str]:
    """1 行（地区名の列・名前の列）の種類と名前。種類は 市（総合計）・地域（地域の合計）・地区（地区の合計）・町丁。
    名前は、地域・地区の合計では地域・地区の名前、町丁では町丁の名前。"""
    label = _compact(name)
    if label == "*総合計*":
        return ROW_CITY, ""
    area_label = _compact(area)
    if label == "*合計*" or label.endswith("地域計") or (label == area_label and label.endswith("計")):
        if not area_label.endswith("計") or len(area_label) < 2:
            raise ValueError(f"{where}: 地域の合計の名前が読めません: {area!r} {name!r}")
        return ROW_AREA, _name(area_label[:-1])
    match = re.fullmatch(r"\*(.+)計\*", label)
    if match:
        return ROW_DISTRICT, _name(match.group(1))
    if label == "" or label.startswith("*"):
        raise ValueError(f"{where}: 名前が読めません: {name!r}")
    return ROW_TOWN, _name(name)


def _entry(kind: str, name: str, district, values, url: str, where: str) -> dict:
    return {
        "kind": kind,
        "name": name,
        "district": district,
        "values": values,
        "url": url,
        "where": where,
    }


def _district_key(code, area) -> tuple[int, str] | None:
    if _compact(code) == "":
        return None
    return (_required(code, "地区名の列"), _name(area))


def _population_entries(rows: list[list], as_of: date, url: str, where: str) -> list[dict]:
    """世帯数・人口のシートの行（原典の順。町丁、地区の合計、…、地域の合計、…、総合計）。"""
    _check_head(
        rows,
        "町丁別人口・世帯集計表",
        {0: {"地区名"}, 2: {"通称町名"}, 3: {"世帯数"}, 4: {"男"}, 5: {"女"}, 6: {"計"}},
        where,
    )
    sheet = _sheet_date(rows, where)
    if sheet != as_of:
        raise ValueError(f"{where}: シートの日付 {sheet} が時点 {as_of} と違います")
    entries: list[dict] = []
    skip = list(POPULATION_SKIP_ROWS.get(as_of, []))
    for index, row in enumerate(rows[3:], 4):
        if _blank(row):
            continue
        spot = f"{where} {index}行目"
        key = tuple(_compact(cell) for cell in row[:7])
        if key in skip:
            skip.remove(key)
            continue
        kind, name = _classify(row[0], row[1], row[2], spot)
        values = {
            "household_total": _required(row[3], spot),
            "population_male": _required(row[4], spot),
            "population_female": _required(row[5], spot),
            "population_total": _required(row[6], spot),
        }
        district = _district_key(row[0], row[1]) if kind == ROW_TOWN else None
        entries.append(_entry(kind, name, district, values, url, spot))
    if skip:
        raise ValueError(f"{where}: POPULATION_SKIP_ROWS の行が原典にありません: {skip}")
    return entries


def _population_sum(items: list[dict]) -> dict[str, int]:
    return {
        key: sum(item[key] for item in items)
        for key in ("household_total", "population_male", "population_female", "population_total")
    }


def _age_cell(value, spot: str) -> int | None:
    """年齢別人口のセル。秘匿（×）は None。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _required(value, spot)
    text = _compact(value).lower()
    if text in _SUPPRESSED:
        return None
    return _required(value, spot)


def _age_entries(rows: list[list], as_of: date, url: str, where: str, tables: dict) -> list[dict]:
    """年齢別人口のシートの、ブロック（0〜100 歳・101 歳以上・合計の 103 行）。"""
    _check_head(
        rows,
        "町丁別・年齢別人口",
        {3: {"年齢"}, 4: {"男"}, 5: {"女"}, 6: {"計"}},
        where,
    )
    if _compact(rows[2][0]) not in {"地区名", "町名"} or (
        _compact(rows[2][0]) == "地区名" and _compact(rows[2][2]) != "通称町名"
    ):
        raise ValueError(f"{where}: 見出しが想定と違います: {rows[2][:8]!r}")
    sheet = _sheet_date(rows, where)
    if sheet != as_of:
        raise ValueError(f"{where}: シートの日付 {sheet} が時点 {as_of} と違います")
    entries: list[dict] = []
    size = len(AGE_LAYOUT) + 1  # 0〜100 歳、101 歳以上、【合計】
    index = 3
    while index < len(rows):
        row = rows[index]
        if _blank(row):
            index += 1
            continue
        if _compact(row[0]).startswith("※"):
            if any(not _blank(r) and not _compact(r[0]).startswith("※") for r in rows[index:]):
                raise ValueError(f"{where}: 注記の後に行があります")
            break
        block = rows[index : index + size]
        spot = f"{where} {index + 1}行目"
        if len(block) < size:
            raise ValueError(f"{spot}: ブロックが途中で終わっています")
        for k, line in enumerate(block):
            label = _compact(line[3])
            wanted = str(k) if k <= MAX_AGE else ("101~" if k == MAX_AGE + 1 else "【合計】")
            if label != wanted:
                raise ValueError(f"{spot}: {k + 1} 行目の年齢が {wanted} ではありません: {line[3]!r}")
            if k > 0 and (_compact(line[0]) != "" or _compact(line[2]) != ""):
                raise ValueError(f"{spot}: ブロックの途中に町丁の名前があります: {line[:4]!r}")
        label = _compact(row[2])
        if label in tables["labels"]:
            kind, name = _classify(row[0], row[1], tables["labels"].pop(label), spot)
        else:
            kind, name = _classify(row[0], row[1], row[2], spot)
        ages = []
        for line in block[: MAX_AGE + 2]:
            cells = tuple(_age_cell(line[i], spot) for i in (4, 5, 6))
            if any(c is None for c in cells) and not all(c is None for c in cells):
                raise ValueError(f"{spot}: 男・女・計の一部だけが秘匿です: {line[4:7]!r}")
            ages.append(cells)
        suppressed = [a[0] is None for a in ages]
        if any(suppressed) and not all(suppressed):
            raise ValueError(f"{spot}: 年齢の一部だけが秘匿です")
        total = tuple(_age_cell(block[-1][i], spot) for i in (4, 5, 6))
        if any(c is None for c in total):
            # 合計の行も秘匿の町丁（年齢ごとの行も秘匿であること）。合計の行・地区の合計・地域の合計では秘匿されない
            if not all(c is None for c in total) or not suppressed[0] or kind != ROW_TOWN:
                raise ValueError(f"{spot}: 合計の行が秘匿です: {block[-1][4:7]!r}")
            if name not in tables["total_suppressed"]:
                raise ValueError(f"{spot}: 総数も秘匿の町丁が AGE_TOTAL_SUPPRESSED にありません: {name}")
            tables["total_suppressed"].discard(name)
        else:
            if total[0] + total[1] != total[2]:
                raise ValueError(f"{spot}: 男 + 女が計と違います: {total}")
            if not suppressed[0]:
                sums = tuple(sum(a[s] for a in ages) for s in range(3))
                expected = tables["differences"].pop((kind, name), None)
                difference = tuple(a - b for a, b in zip(sums, total))
                if difference != (expected or (0, 0, 0)):
                    raise ValueError(
                        f"{spot}: 年齢の和 {sums} が合計 {total} と違います（差 {difference}。表の差 {expected}）"
                    )
        values = {"total": total, "ages": None if suppressed[0] else ages}
        district = _district_key(row[0], row[1]) if kind == ROW_TOWN else None
        entries.append(_entry(kind, name, district, values, url, spot))
        index += size
    return entries


def _build_tree(entries: list[dict], sum_check, where: str, duplicates: list[tuple[str, str]] = ()) -> dict:
    """行の並びから、市（総合計）→ 地域 → 地区 → 町丁の木を作る。
    町丁は地区の合計の行の前、地区は地域の合計の行の前にある。合計の行は、子の和と一致すること。"""
    areas: list[dict] = []
    districts: list[dict] = []
    current: dict | None = None
    city: dict | None = None
    for entry in entries:
        spot = entry["where"]
        if city is not None:
            raise ValueError(f"{spot}: 総合計の行の後に行があります")
        kind = entry["kind"]
        if kind == ROW_TOWN:
            key = entry["district"]
            if current is None:
                if key is None:
                    raise ValueError(f"{spot}: 地区の名前がありません: {entry['name']}")
                current = {"key": key, "towns": [], "total": None}
            elif key is not None and key != current["key"]:
                raise ValueError(f"{spot}: 地区の合計の行がないまま次の地区に移りました: {current['key']} {key}")
            current["towns"].append(entry)
        elif kind == ROW_DISTRICT:
            if current is None or not current["towns"]:
                raise ValueError(f"{spot}: 町丁の行のない地区の合計です: {entry['name']}")
            name = current["key"][1]
            if entry["name"] not in (name, name.removesuffix("地区")) and entry["name"].removesuffix("地区") != name:
                raise ValueError(f"{spot}: 地区の合計の名前 {entry['name']} が地区 {name} と違います")
            current["total"] = entry
            current["name"] = name
            districts.append(current)
            current = None
        elif kind == ROW_AREA:
            if current is not None or not districts:
                raise ValueError(f"{spot}: 地区のない地域の合計です: {entry['name']}")
            areas.append({"name": entry["name"], "total": entry, "districts": districts})
            districts = []
        else:
            if current is not None or districts:
                raise ValueError(f"{spot}: 地域の合計の行がないまま総合計になりました")
            city = entry
    if current is not None or districts:
        raise ValueError(f"{where}: 合計の行がないまま終わりました")
    # 町丁の名前は、地区ごとに一意であること（同じ町丁が別の地区に分かれて載るのは、別の行）
    for area in areas:
        for district in area["districts"]:
            names = [t["name"] for t in district["towns"]]
            duplicated = sorted({n for n in names if names.count(n) > 1})
            allowed = [t for d, t in duplicates if d == district["name"]]
            if duplicated != sorted(allowed) or any(names.count(n) != 2 for n in allowed):
                raise ValueError(f"{where}: 地区 {district['name']} に同じ町丁があります: {duplicated}（表: {allowed}）")
    # 合計の行は子の和と一致する
    for area in areas:
        for district in area["districts"]:
            sum_check(district["total"], [t["values"] for t in district["towns"]], f"{where} 地区 {district['name']}")
        sum_check(area["total"], [d["total"]["values"] for d in area["districts"]], f"{where} 地域 {area['name']}")
    if city is not None:
        sum_check(city, [a["total"]["values"] for a in areas], f"{where} 市")
    return {"city": city, "areas": areas}


def _check_population_sum(total: dict, children: list[dict], where: str) -> None:
    actual = _population_sum(children)
    expected = total["values"]
    if actual != expected:
        raise ValueError(f"{where}: 合計の行 {expected} が子の和 {actual} と違います")


def _check_age_sum(total: dict, children: list[dict], where: str) -> None:
    """合計の行の総数が、子の総数の和と一致すること。総数も秘匿の町丁があるときは、その分の人口は分からないので、
    和が合計の行以下であることだけを確かめる。"""
    known = [c["total"] for c in children if c["total"][0] is not None]
    actual = tuple(sum(c[s] for c in known) for s in range(3))
    expected = total["values"]["total"]
    if len(known) == len(children):
        if actual != expected:
            raise ValueError(f"{where}: 合計の行 {expected} が子の総数の和 {actual} と違います")
    elif any(a > e for a, e in zip(actual, expected)):
        raise ValueError(f"{where}: 合計の行 {expected} が子の総数の和 {actual} より小さいです")


def _flatten(tree: dict):
    """市 → 地域 → 地区 → 町丁の順（親が先）の (row_type, name, entry)。"""
    if tree["city"] is not None:
        yield ROW_CITY, "", tree["city"]
    for area in tree["areas"]:
        yield ROW_AREA, area["name"], area["total"]
        for district in area["districts"]:
            yield ROW_DISTRICT, district["name"], district["total"]
            for town in district["towns"]:
                yield ROW_TOWN, town["name"], town


def parse_population(as_of: date, url: str, data: bytes) -> list[dict]:
    """1 時点の行。市（総合計）、地域、地区、その地区の町丁の順に、親の行の後に子の行が続く。"""
    where = f"{url} {as_of}"
    entries = _population_entries(_sheet_rows(data), as_of, url, where)
    tree = _build_tree(entries, lambda total, children, spot: _check_population_sum(total, children, spot), where)
    # 総合計の行が無いシート（月次の更新の途中のファイルなど）は、市の行を作らない。地域・地区・町丁の和は検査する
    records = []
    for row_type, name, entry in _flatten(tree):
        records.append(
            {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": len(records) + 1,
                "city_code": CITY_CODE,
                "city_and_county": CITY_NAME,
                "row_type": row_type,
                "street_address": name,
                **{k: str(v) for k, v in entry["values"].items()},
                "source_url": entry["url"],
            }
        )
    return records


def parse_age(as_of: date, files: list[tuple[str, bytes]]) -> list[dict]:
    """1 時点の行。files は、富山地域その 1・その 2・ほかの地域の (URL, Excel)。as_of は、シートの日付（取り込む時点）。
    市（総合計）、地域、地区、町丁の順に、親の行の後に子の行が続き、行ごとに、総数と 0〜100 歳・101 歳以上の行がある。"""
    entries: list[dict] = []
    tables = {
        "labels": dict(AGE_LABEL_CORRECTIONS.get(as_of, {})),
        "differences": dict(AGE_SUM_DIFFERENCES.get(as_of, {})),
        "total_suppressed": set(AGE_TOTAL_SUPPRESSED.get(as_of, set())),
    }
    for url, data in files:
        where = f"{url} {as_of}"
        entries += _age_entries(_sheet_rows(data), as_of, url, where, tables)
    for name, left in tables.items():
        if left:
            raise ValueError(f"{as_of}: 対応表（{name}）の対象が原典にありません: {list(left)}")
    tree = _build_tree(entries, _check_age_sum, f"{as_of}", AGE_DUPLICATE_TOWNS.get(as_of, []))
    if tree["city"] is None:
        raise ValueError(f"{as_of}: 年齢別人口に総合計のブロックがありません")
    records = []
    row_order = 0
    for row_type, name, entry in _flatten(tree):
        row_order += 1
        base = {
            "year": str(as_of.year),
            "as_of_date": as_of.isoformat(),
            "row_order": row_order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": row_type,
            "street_address": name,
            "source_url": entry["url"],
        }
        total = entry["values"]["total"]
        ages = entry["values"]["ages"]
        # 秘匿された町丁は、総数だけに値があり、年齢ごとの行は空欄（NULL）（総数も秘匿の町丁は、総数も NULL）
        lines = [(AGE_TOTAL, "", "", total)]
        for k, (group, age_from, age_to) in enumerate(AGE_LAYOUT):
            lines.append(
                (group, str(age_from), "" if age_to is None else str(age_to), None if ages is None else ages[k])
            )
        for group, age_from, age_to, cells in lines:
            hidden = cells is None or cells[0] is None
            records.append(
                base
                | {
                    "age_group": group,
                    "age_from": age_from,
                    "age_to": age_to,
                    "population_total": "" if hidden else str(cells[2]),
                    "population_male": "" if hidden else str(cells[0]),
                    "population_female": "" if hidden else str(cells[1]),
                }
            )
    return records


# ---- 取得 ----


def _cache_path(cache: Path, url: str) -> Path:
    parts = url.split("?")[0].split("/")
    return cache / re.sub(r"[^0-9A-Za-z._-]", "_", f"{parts[-3]}_{parts[-1]}")


def _check_file(path: Path, url: str) -> None:
    """壊れていない xlsx（zip）であること（エラーページの HTML や、途中で切れたファイルを取り込まないため）。"""
    import zipfile

    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
    except zipfile.BadZipFile as error:
        raise OSError(f"{url}: xlsx として読めません: {error}") from error
    if bad is not None:
        raise OSError(f"{url}: xlsx の中のファイルが壊れています: {bad}")


class _Fetcher:
    """ファイルを取得してキャッシュに置く。時点の年が直近の REFRESH_YEARS 年以内のものは毎回取得し直す。"""

    def __init__(self, cache: Path, refresh_from_year: int):
        self.cache = cache
        self.refresh_from_year = refresh_from_year
        self.done: set[str] = set()
        self.lock = threading.Lock()

    def get(self, item: tuple[date, str]) -> tuple[Path, str]:
        as_of, url = item
        path = _cache_path(self.cache, url)
        with self.lock:
            fresh = url in self.done
            self.done.add(url)
        if fresh or (path.exists() and as_of.year < self.refresh_from_year):
            return path, "cached"
        temporary = path.with_suffix(path.suffix + ".part")
        for attempt in range(RETRIES):
            try:
                temporary.write_bytes(_get(url))
                _check_file(temporary, url)
                break
            except (OSError, http.client.HTTPException) as error:
                if attempt == RETRIES - 1:
                    raise
                logger.warning(f"  retry {url}: {error}")
                time.sleep(2 * (attempt + 1))
        temporary.replace(path)
        return path, "downloaded"


def _write(f, rows: list[dict]) -> None:
    for row in rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _source_entry(
    kind: str,
    as_of: date,
    page: str,
    url: str,
    status: str,
    fetched_at: str,
    row_count: int,
) -> dict:
    return {
        "kind": kind,
        "as_of_date": as_of.isoformat(),
        "page": page,
        "url": url,
        "fetched_at": fetched_at,
        "status": status,
        "row_count": row_count,
    }


def cross_check(age_rows: list[dict], population_rows: list[dict]) -> None:
    """年齢別人口の総数が、同じ月末の世帯数・人口の表の人口（総数・男・女）と、市・地域・地区・町丁のすべての行で一致すること。
    町丁は、地区の中の名前で照合する。一致しない・片方にしかない行があれば止まる。"""

    def rows_of(rows: list[dict], only_total: bool) -> dict:
        found: dict[tuple, tuple] = {}
        district = None
        for row in rows:
            if only_total and row["age_group"] != AGE_TOTAL:
                continue
            if row["row_type"] == ROW_DISTRICT:
                district = row["street_address"]
            elif row["row_type"] in (ROW_CITY, ROW_AREA):
                district = None
            key = (row["row_type"], district if row["row_type"] == ROW_TOWN else None, row["street_address"])
            if key in found:
                raise ValueError(f"{key}: 行が重複しています")
            # 総数も秘匿の町丁（None）は、値を比べない
            found[key] = (
                None
                if row["population_total"] == ""
                else (
                    int(row["population_total"]),
                    int(row["population_male"]),
                    int(row["population_female"]),
                )
            )
        return found

    left = rows_of(age_rows, True)
    right = rows_of(population_rows, False)
    only_age = sorted(set(left) - set(right))
    only_population = sorted(set(right) - set(left))
    differ = sorted(k for k in set(left) & set(right) if left[k] is not None and left[k] != right[k])
    if only_age or only_population or differ:
        raise ValueError(
            "年齢別人口と世帯数・人口の行が合いません: "
            f"年齢別だけ {only_age[:5]}、人口だけ {only_population[:5]}、値が違う {differ[:5]}"
        )


def _is_population_sheet(data: bytes) -> bool:
    return _compact(_sheet_rows(data)[0][0]) == _compact("町丁別人口・世帯集計表")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。年齢別人口は、同じ月末の世帯数・人口の表があれば
    （平成 26 年 3 月末から）、町丁の総数を突き合わせる。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    _check_terms(_get_retrying(TERMS_URL).decode("utf-8"))
    population_links, age_links = listing(_api_packages())
    if not population_links or not age_links:
        raise RuntimeError(f"ファイルが見つかりません: {API}?q={SEARCH_QUERY}")
    population_selected = _select_points(population_links)
    age_selected = _select_points(age_links)
    logger.info(
        f"  population points: {len(population_selected)} ({population_selected[0]} - {population_selected[-1]})"
    )
    logger.info(f"  age points: {len(age_selected)} ({age_selected[0]} - {age_selected[-1]})")

    population_files = {as_of: _one(population_links, as_of) for as_of in population_selected}
    age_files = {as_of: _age_files(age_links, as_of) for as_of in age_selected}
    # 突き合わせ用の、年齢別人口の時点（シートの日付）と同じ月末の世帯数・人口のファイル
    references: dict[date, dict] = {}
    for as_of in age_selected:
        label_date = AGE_LABEL_DATES.get(as_of, as_of)
        if label_date in population_links and label_date not in population_files:
            references[label_date] = _one(population_links, label_date)

    needed: dict[str, tuple[date, dict]] = {}
    for group in (
        [(d, i) for d, i in population_files.items()],
        [(d, i) for d, items in age_files.items() for i in items],
        [(d, i) for d, i in references.items()],
    ):
        for as_of, item in group:
            needed.setdefault(item["url"], (as_of, item))
    fetcher = _Fetcher(cache, max(population_selected[-1], age_selected[-1]).year - REFRESH_YEARS + 1)
    urls = list(needed)
    with ThreadPoolExecutor(WORKERS) as pool:
        results = dict(zip(urls, pool.map(fetcher.get, [(needed[u][0], u) for u in urls])))
    fetched_at = datetime.now(UTC).isoformat()

    entries = []
    row_count = age_row_count = 0
    population_by_date: dict[date, list[dict]] = {}
    with (
        (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out,
        (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as age_out,
    ):
        for as_of in population_selected:
            item = population_files[as_of]
            path, status = results[item["url"]]
            rows = parse_population(as_of, item["url"], path.read_bytes())
            population_by_date[as_of] = rows
            _write(out, rows)
            row_count += len(rows)
            entries.append(
                _source_entry("population", as_of, item["page"], item["url"], status, fetched_at, len(rows))
            )
            logger.info(f"  {as_of}: population {len(rows)} rows")
        for as_of in age_selected:
            group = age_files[as_of]
            label_date = AGE_LABEL_DATES.get(as_of, as_of)
            rows = parse_age(label_date, [(i["url"], results[i["url"]][0].read_bytes()) for i in group])
            reference = population_links.get(label_date)
            if label_date in POPULATION_WRONG_FILES:
                if _is_population_sheet(results[references[label_date]["url"]][0].read_bytes()):
                    raise ValueError(f"{label_date}: 世帯数・人口の表になりました（POPULATION_WRONG_FILES から外します）")
            elif label_date in population_by_date:
                cross_check(rows, population_by_date[label_date])
            elif reference is not None:
                item = references[label_date]
                path, _ = results[item["url"]]
                cross_check(rows, parse_population(label_date, item["url"], path.read_bytes()))
            _write(age_out, rows)
            age_row_count += len(rows)
            for item in group:
                count = sum(1 for r in rows if r["source_url"] == item["url"])
                entries.append(
                    _source_entry("age", label_date, item["page"], item["url"], results[item["url"]][1], fetched_at, count)
                )
            logger.info(f"  {label_date}: age {len(rows)} rows")
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(f"  town_population: {row_count} rows / {len(population_selected)} points")
    logger.info(f"  town_population_by_age: {age_row_count} rows / {len(age_selected)} points")
