"""八王子市「町丁別世帯数及び人口」「町丁別年齢別人口」のダウンロード。

八王子市のオープンデータカタログ（クリエイティブ・コモンズ CC BY）の「人口関連オープンデータ一覧」に載る、
「町丁別世帯数及び人口（エクセル）」と「町丁別年齢別人口（エクセル）」を取り込む。

- 世帯数と人口: 年度ごとのページに、月末ごとの Excel がある。先頭のシートに、総数（全市の合計）の行と町丁の行が並ぶ。
  2012 年 7 月末より前の表は、見出しに外国人を含むことの記載が無く、日本人だけの値。
- 年齢別人口: 年ごとのページに、3・6・9・12 月末の Excel がある。「町丁別年齢別一覧」のシートに、
  全市と町丁ごとの 合計・男・女 の行があり、列は総数、年齢 3 区分、5 歳階級（100 歳以上まで）。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import calendar
import html
import http.client
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

import openpyxl
import xlrd

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.hachioji.tokyo.jp"
CATALOG_PAGE = SITE + "/contents/open/002/p005866.html"
TOWN_PAGE = SITE + "/hachiouji/jinko/004/index.html"
AGE_PAGE = SITE + "/hachiouji/jinko/005/index.html"
# カタログのページの本文に、この文（NFKC・空白なしで比べる）と、2 つの一覧へのリンクが無ければ止める
LICENSE_SENTENCES = (
    "オープンデータカタログページ(以下、「カタログページ」と言います。)で提供するデータは、クリエイティブ・コモンズ・ライセンス「CCBY」を採用しています。",
    "八王子市、CCBY4.0",
)

# 毎回取得し直す、ファイルの時点の年（直近の年から数える）の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "13201"
CITY_NAME = "八王子市"

ROW_CITY = "市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 100, 5)
] + [("100歳以上", 100, None)]

# 年齢別の表の、3 列目からの見出し（NFKC・空白なし）
_AGE_HEADER = (
    ["総数", "0歳~14歳", "15歳~64歳", "65歳~"]
    + [f"{low}~{low + 4}" for low in range(0, 100, 5)]
    + ["100~"]
)
# 年齢 3 区分の列 -> 対応する 5 歳階級の列
_SUBTOTALS = {1: range(4, 7), 2: range(7, 17), 3: range(17, 25)}

_ERA_START = {"平成": 1988, "令和": 2018}
_VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空け、失敗したら取り直す。"""
    global _next_request
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _fetch_file(url: str, path: Path, cached: bool) -> str:
    """ファイルを path に置く。cached で path があれば取得しない。Excel でない中身（エラーページなど）は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    magic = b"PK" if url.endswith(".xlsx") else b"\xd0\xcf\x11\xe0"
    if not body.startswith(magic):
        raise OSError(f"{url}: Excel のファイルではありません")
    path.write_bytes(body)
    return "downloaded"


# ---- ページの読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _text(fragment: str) -> str:
    return _compact(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def _anchors(page: str, base: str) -> list[tuple[str, str]]:
    """（絶対 URL, リンクの文字）。"""
    return [
        (urljoin(base, html.unescape(href)), _text(label))
        for href, label in re.findall(r'<a\b[^>]*?href="([^"]*)"[^>]*>(.*?)</a>', page, re.S)
    ]


def check_license(page: str) -> None:
    text = _text(page)
    if any(_compact(sentence) not in text for sentence in LICENSE_SENTENCES):
        raise RuntimeError(f"{CATALOG_PAGE}: ライセンス（CC BY 4.0）の表示が見つかりません")
    missing = {TOWN_PAGE, AGE_PAGE} - {url for url, _ in _anchors(page, CATALOG_PAGE)}
    if missing:
        raise RuntimeError(f"{CATALOG_PAGE}: 一覧へのリンクがありません: {sorted(missing)}")


def year_pages(index: str, url: str) -> list[str]:
    """一覧のページにある、年（年度）ごとの Excel のページ。"""
    prefix = url.rsplit("/", 1)[0] + "/"
    pattern = r"町丁別世帯数及び人口\(エクセル\)" if url == TOWN_PAGE else r"町丁別年齢別人口\("
    pages = [u for u, label in _anchors(index, url) if u.startswith(prefix) and re.search(pattern, label)]
    if not pages:
        raise RuntimeError(f"{url}: 年ごとのページのリンクがありません")
    return list(dict.fromkeys(pages))


def _era_year(era: str, year: str) -> int:
    return _ERA_START[era] + (1 if year == "元" else int(year))


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def listing(page: str, url: str) -> dict[date, str]:
    """年ごとのページの Excel。時点 -> URL。

    リンクの文字に元号が無いとき（「4月末日現在」）は、ページの題の年度から年を決める。"""
    anchors = [(u, label) for u, label in _anchors(page, url) if re.search(r"\.xlsx?$", u)]
    labeled = {u for u, label in anchors if label}
    fiscal = re.search(r"(平成|令和)(元|\d+)年度", _text("".join(re.findall(r"<title>.*?</title>", page, re.S))))
    found: dict[date, str] = {}
    for file_url, label in anchors:
        if not label and file_url in labeled:
            continue
        match = re.match(r"(?:(平成|令和)(元|\d+)年)?(\d{1,2})月末日現在", label)
        if not match or not (match[1] or fiscal):
            raise ValueError(f"{url}: リンクの時点が読めません: {label!r}")
        month = int(match[3])
        year = _era_year(match[1], match[2]) if match[1] else _era_year(fiscal[1], fiscal[2]) + (month < 4)
        as_of = _month_end(year, month)
        if found.setdefault(as_of, file_url) != file_url:
            raise ValueError(f"{url}: {as_of} のファイルが複数あります: {found[as_of]} / {file_url}")
    if not found:
        raise RuntimeError(f"{url}: Excel のリンクがありません")
    return found


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。"""
    points = sorted(points)
    selected = set()
    for year in range(points[0].year, points[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(points, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    selected.add(points[-1])
    return sorted(selected)


# ---- Excel の読み取り ----


def read_book(data: bytes) -> dict[str, list[list]]:
    """シート名（NFKC・空白なし） -> 行。"""
    if data.startswith(b"PK"):
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        return {
            _compact(sheet.title): [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
            for sheet in book.worksheets
        }
    book = xlrd.open_workbook(file_contents=data)
    return {_compact(sheet.name): [sheet.row_values(i) for i in range(sheet.nrows)] for sheet in book.sheets()}


def _name(value) -> str:
    """町丁の名前。空白と異体字セレクタを除き、数字を半角にそろえる。漢字にはさまれた「ケ」は「ヶ」にする
    （同じ町を「絹ｹ丘」「絹ケ丘」「絹ヶ丘」の 3 通りで書いた表がある）。"""
    text = _compact(re.sub("[\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", str(value)))
    return re.sub("(?<=[一-鿿])ケ(?=[一-鿿])", "ヶ", text)


def _integer(value, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"{where}: 人数が 0 以上の整数ではありません: {value!r}")
    return int(value)


def _sheet_month(value) -> tuple[int, int] | None:
    """シートの日付の (年, 月)。「令和8年9月末日現在」か、Excel の日付の値。"""
    if isinstance(value, datetime):
        return value.year, value.month
    if isinstance(value, (int, float)):
        day = date(1899, 12, 30) + timedelta(days=int(value))
        return day.year, day.month
    match = re.search(r"(平成|令和)(元|\d+)年(\d{1,2})月末", _compact(value))
    return (_era_year(match[1], match[2]), int(match[3])) if match else None


def _check_date(rows: list[list], as_of: date, where: str) -> None:
    found = {_sheet_month(cell) for row in rows for cell in row if cell != ""} - {None}
    if found != {(as_of.year, as_of.month)}:
        raise ValueError(f"{where}: シートの日付 {sorted(found)} が時点 {as_of} と違います")


def parse_town(rows: list[list], as_of: date, where: str) -> list[tuple[str, list[int]]]:
    """町丁別の表。(名前, 値) を全市（名前は空）、町丁の順に返す。値は世帯数・人口・男・女。
    町丁の和が総数の行と、男女の和が人口と一致すること。"""
    head = next((i for i, row in enumerate(rows) if row and _compact(row[0]) == "総数"), None)
    if head is None:
        raise ValueError(f"{where}: 総数の行がありません")
    _check_date(rows[:head], as_of, where)
    labels = [[_compact(c) for c in (list(row) + [""] * 5)[:5]] for row in rows[:head]]
    if not any(row[2:] == ["男", "女", "総数"] for row in labels) or not any(
        row[1].startswith("世帯数") for row in labels
    ):
        raise ValueError(f"{where}: 見出しが想定と違います")
    entries = []
    for index in range(head, len(rows)):
        row = list(rows[index]) + [""] * 5
        if all(_compact(c) == "" for c in row):
            continue
        spot = f"{where} {index + 1}行目"
        name = _name(row[0])
        if not name or any(_compact(c) != "" for c in row[5:]):
            raise ValueError(f"{spot}: 行が想定と違います")
        household, male, female, total = (_integer(v, spot) for v in row[1:5])
        if male + female != total:
            raise ValueError(f"{spot}: 男女の和が人口と合いません")
        entries.append(("" if index == head else name, [household, total, male, female]))
    if len(entries) < 2 or [sum(c) for c in zip(*(v for _, v in entries[1:]))] != entries[0][1]:
        raise ValueError(f"{where}: 町丁の和が総数の行と合いません")
    names = [name for name, _ in entries]
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
    return entries


def parse_age(rows: list[list], as_of: date, where: str) -> list[tuple[str, list[list[int]]]]:
    """町丁別年齢別一覧のシート。(名前, [合計, 男, 女]) を全市（名前は空）、町丁の順に返す。値は _AGE_HEADER の順。"""
    width = 2 + len(_AGE_HEADER)
    head = next((i for i, row in enumerate(rows) if len(row) > 2 and _compact(row[2]) == "総数"), None)
    if head is None or [_compact(c) for c in rows[head][2:width]] != _AGE_HEADER:
        raise ValueError(f"{where}: 見出しが想定と違います")
    _check_date(rows[:head], as_of, where)
    lines = [list(row) for row in rows[head + 1 :] if any(_compact(c) != "" for c in row)]
    if len(lines) % 3:
        raise ValueError(f"{where}: 合計・男・女の 3 行ずつになっていません")
    entries = []
    for start in range(0, len(lines), 3):
        group = lines[start : start + 3]
        name = _name(group[0][0])
        spot = f"{where} {name}"
        kinds = [_compact(row[1]) for row in group]
        if not name or kinds != ["総数" if not start else "合計", "男", "女"] or any(_name(r[0]) for r in group[1:]):
            raise ValueError(f"{spot}: 行が想定と違います: {kinds}")
        if not start and name != CITY_NAME:
            raise ValueError(f"{spot}: 先頭が全市の行ではありません")
        if any(_compact(c) != "" for row in group for c in row[width:]):
            raise ValueError(f"{spot}: 想定より多い列があります")
        values = [[_integer(v, spot) for v in row[2:width]] for row in group]
        for line in values:
            if sum(line[4:]) != line[0] or any(line[i] != sum(line[j] for j in ages) for i, ages in _SUBTOTALS.items()):
                raise ValueError(f"{spot}: 年齢の和が合いません")
        if [m + f for m, f in zip(values[1], values[2])] != values[0]:
            raise ValueError(f"{spot}: 男女の和が合いません")
        entries.append(("" if not start else name, values))
    if len(entries) < 2:
        raise ValueError(f"{where}: 町丁の行がありません")
    for sex in range(3):
        if [sum(c) for c in zip(*(v[sex] for _, v in entries[1:]))] != entries[0][1][sex]:
            raise ValueError(f"{where}: 町丁の和が全市の行と合いません")
    names = [name for name, _ in entries]
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
    return entries


# ---- 行の組み立て ----


def _base_row(as_of: date, order: int, name: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": ROW_TOWN if name else ROW_CITY,
        "street_address": name,
    }


def population_rows(entries: list, as_of: date, url: str) -> list[dict]:
    return [
        _base_row(as_of, order, name) | dict(zip(_VALUE_KEYS, map(str, values))) | {"source_url": url}
        for order, (name, values) in enumerate(entries, 1)
    ]


def age_rows(entries: list, as_of: date, url: str) -> list[dict]:
    """町丁ごとに、総数と 5 歳階級の行。"""
    groups = [(AGE_TOTAL, None, None, 0)] + [(*band, index) for index, band in enumerate(AGE_BANDS, 4)]
    return [
        _base_row(as_of, order, name)
        | {
            "age_group": group,
            "age_from": "" if low is None else str(low),
            "age_to": "" if high is None else str(high),
            "population_total": str(total[index]),
            "population_male": str(male[index]),
            "population_female": str(female[index]),
            "source_url": url,
        }
        for order, (name, (total, male, female)) in enumerate(entries, 1)
        for group, low, high, index in groups
    ]


def check_match(population: list[dict], by_age: list[dict]) -> None:
    """同じ時点がある年齢別の総数の行が、町丁別の人口（名前・人口・男・女）と一致すること。"""
    keys = ("street_address", "population_total", "population_male", "population_female")
    for as_of in {r["as_of_date"] for r in population} & {r["as_of_date"] for r in by_age}:
        town = [tuple(r[k] for k in keys) for r in population if r["as_of_date"] == as_of]
        age = [tuple(r[k] for k in keys) for r in by_age if r["as_of_date"] == as_of and r["age_group"] == AGE_TOTAL]
        if town != age:
            raise ValueError(f"{as_of}: 年齢別の表と町丁別の世帯数と人口の表が合いません")


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    check_license(_get(CATALOG_PAGE).decode("utf-8"))
    files: dict[str, dict[date, tuple[str, str]]] = {}
    for kind, index_url in (("population", TOWN_PAGE), ("age", AGE_PAGE)):
        files[kind] = {}
        for page in year_pages(_get(index_url).decode("utf-8"), index_url):
            for as_of, url in listing(_get(page).decode("utf-8"), page).items():
                if as_of in files[kind]:
                    raise ValueError(f"{as_of}: ファイルが複数あります: {files[kind][as_of][0]} / {url}")
                files[kind][as_of] = (url, page)

    fetched_at = datetime.now(UTC).isoformat()
    entries, outputs = [], {"population": [], "age": []}
    for kind, found in files.items():
        refresh_from = max(found).year - REFRESH_YEARS + 1
        for as_of in _select_points(found):
            url, page = found[as_of]
            # ファイル名は年度をまたいで同じものがあるので、ページの名前を付けて保存する
            path = cache / f"{page.rsplit('/', 1)[-1][:-5]}_{url.rsplit('/', 1)[-1]}"
            status = _fetch_file(url, path, as_of.year < refresh_from)
            book = read_book(path.read_bytes())
            where = f"{url} {as_of}"
            if kind == "population":
                if "町丁別" not in book:
                    raise ValueError(f"{where}: シートがありません: 町丁別")
                rows = population_rows(parse_town(book["町丁別"], as_of, where), as_of, url)
            else:
                if "町丁別年齢別一覧" not in book:
                    raise ValueError(f"{where}: シートがありません: 町丁別年齢別一覧")
                rows = age_rows(parse_age(book["町丁別年齢別一覧"], as_of, where), as_of, url)
            outputs[kind] += rows
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": page,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": status,
                    "row_count": len(rows),
                }
            )
            logger.info(f"  {as_of}: {kind} {len(rows)} rows")
    check_match(outputs["population"], outputs["age"])
    _write(dest / _OUTPUT_FILENAME, outputs["population"])
    _write(dest / _AGE_OUTPUT_FILENAME, outputs["age"])
    _write(dest / _SOURCE_FILENAME, entries)
