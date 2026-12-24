"""鳥取市「町別世帯数・人口」「町別世帯数、年齢(5歳階級)別人口」のダウンロード。

鳥取市公式ウェブサイト（公共データ利用規約 第1.0版）から、住民基本台帳による町丁別の人口を取り込む。

- 町別世帯数・人口のページには、年ごとの Excel（月ごとに 1 シート。2000 年までは 3・9・12 月の 3 シート）と、
  今年の月ごとの Excel がある。町の行の後ろに地区の「計」、旧市町村の「計」、最後に「鳥取市計」の行がある。
- 年齢別の表は四半期ごとのページで、全地区の Excel を使う。2001 年 3 月末は 1 町 2 行（階級ごとの総数の下に男・女）、
  2001 年 12 月末からは 1 町 3 行（男・女・計）。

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
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

import openpyxl
import xlrd

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.tottori.lg.jp"
TOWN_PAGE = SITE + "/page/1012.html"
AGE_PAGE = SITE + "/page/1020.html"
LICENSE_PAGE = SITE + "/site/userguide/30271.html"
LICENSE_NAME = "公共データ利用規約(第1.0版)"
LICENSE_URL = "https://www.digital.go.jp/resources/open_data/public_data_license_v1.0"

# 毎回取得し直すファイルの年（最新の年から数える）の数。月ごとのファイルは毎回取得し直す
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "31201"
CITY_NAME = "鳥取市"

ROW_CITY = "市"
ROW_AREA = "地域"
ROW_TOWN = "町丁"
CITY_TOTAL = "鳥取市計"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 100, 5)
] + [("100歳以上", 100, None)]

# 2017-12-31 の表は、旧町村ごとの末尾の町の名前が「〜町計」になっている（直後に本来の「〜町計」の行がある）。
# 前後の年の表の同じ位置にある町の名前にする
MISLABELED_DATE = date(2017, 12, 31)
MISLABELED_TOWNS = {
    "国府町計": "国府町新通り四丁目",
    "福部町計": "福部町岩戸",
    "河原町計": "河原町北村",
    "用瀬町計": "用瀬町赤波",
    "佐治町計": "佐治町栃原",
    "気高町計": "気高町奥沢見",
    "鹿野町計": "鹿野町河内",
    "青谷町計": "青谷町長和瀬",
}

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


def check_license(page: str, url: str) -> None:
    text = _compact(html.unescape(re.sub(r"<[^>]+>", "", page)))
    if _compact(LICENSE_NAME) not in text or LICENSE_URL not in page:
        raise RuntimeError(f"{url}: ライセンス（公共データ利用規約 第1.0版）の表示が見つかりません")


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, year: str) -> int:
    return {"平成": 1988, "令和": 2018}[era] + (1 if year == "元" else int(year))


def _anchors(page: str) -> list[tuple[str, str]]:
    """(href, 文字（NFKC・空白なし）) の一覧。"""
    return [
        (href, _compact(html.unescape(re.sub(r"<[^>]+>", "", text))))
        for href, text in re.findall(r'<a\s[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    ]


def _add(files: dict, as_of: date, item: dict) -> None:
    if files.get(as_of, item) != item:
        raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]['url']} / {item['url']}")
    files[as_of] = item


def town_listing(page: str) -> dict[date, dict]:
    """町別世帯数・人口のページの、時点 -> ファイル。"""
    files: dict[date, dict] = {}
    for href, text in _anchors(page):
        head = re.match(r"(平成|令和)(元|\d+)年(.*?)\[Excel", text)
        if not head or not re.search(r"/uploaded/attachment/\d+\.xlsx?$", href):
            continue
        year, rest = _era_year(head[1], head[2]), head[3]
        if "～" in rest or "~" in rest:
            months = range(1, 13)
        else:
            months = [int(m) for m in re.findall(r"(\d+)月", rest)]
        item = {"url": urljoin(TOWN_PAGE, href), "page": TOWN_PAGE, "year": year, "monthly": len(months) == 1}
        if not months:
            raise ValueError(f"{TOWN_PAGE}: 月が読めません: {text!r}")
        for month in months:
            _add(files, _month_end(year, month), item)
    return files


def age_listing(page: str) -> dict[date, str]:
    """年齢別の一覧ページの、時点 -> 時点のページの URL。"""
    pages: dict[date, str] = {}
    year = None
    pattern = r'(平成|令和)(元|\d+)年\s*<|<a\s[^>]*?href="(/page/\d+\.html)"[^>]*>\s*([0-9０-９]+)\s*(?:月分|分)'
    for match in re.finditer(pattern, page):
        if match[1]:
            year = _era_year(match[1], _compact(match[2]))
        elif year:
            pages.setdefault(_month_end(year, int(_compact(match[4]))), urljoin(AGE_PAGE, match[3]))
    return pages


def age_file(page: str, url: str) -> str:
    """時点のページの、市の全地区の Excel の URL。"""
    found = [
        href
        for href, text in _anchors(page)
        if re.match(r"鳥取市全(地区|区域)\[Excel", text) and re.search(r"\.xlsx?$", href)
    ]
    if len(found) != 1:
        raise ValueError(f"{url}: 全地区の Excel が 1 つではありません: {found}")
    return urljoin(url, found[0])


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


def read_book(data: bytes) -> dict[date, list[list]]:
    """シートの日付 -> 行。"""
    if data.startswith(b"PK"):
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        sheets = [
            [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
            for sheet in book.worksheets
        ]
    else:
        book = xlrd.open_workbook(file_contents=data)
        sheets = [[sheet.row_values(i) for i in range(sheet.nrows)] for sheet in book.sheets()]
    result = {}
    for rows in sheets:
        as_of = _sheet_date(rows)
        if as_of in result:
            raise ValueError(f"{as_of}: 同じ日付のシートが複数あります")
        result[as_of] = rows
    return result


def _sheet_date(rows: list[list]) -> date:
    for row in rows[:4]:
        for cell in row:
            match = re.search(r"(平成|令和)(元|\d+)年(\d{1,2})月(\d{1,2})日?現在", _compact(cell))
            if match:
                return _month_end(_era_year(match[1], match[2]), int(match[3]))
    raise ValueError("シートの日付がありません")


def _integer(value) -> int:
    """人数のセル。空欄は 0（原典の「空欄は0」）。文字列の数字は数値にする。"""
    if isinstance(value, str):
        if not value.strip():
            return 0
        if _compact(value).isdigit():
            return int(_compact(value))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"人数が 0 以上の整数ではありません: {value!r}")
    return int(value)


def _sum(items: list[list[int]]) -> list[int]:
    return [sum(column) for column in zip(*items)]


def _matches(members: list[list], parent: list) -> bool:
    """町の和が合計の行と合うか。階級を秘匿した町（値が None）がある場合は、人口の和が一致し、
    合計の行の階級ごとの人口から公表している町の和を引いた残りが、秘匿した町の人口の合計になることを確かめる。"""
    if not any(None in values for values in members):
        return _sum(members) == parent
    rest = [total - sum(values[i] or 0 for values in members) for i, total in enumerate(parent)]
    hidden = sum(values[0] for values in members if None in values)
    return rest[0] == 0 and min(rest) >= 0 and sum(rest[1:]) == hidden


def _area_name(label: str) -> str | None:
    """旧市町村の合計の行の名前。地区の合計の行（「計」「〜地区計」「〜地区」「第1区計」）は None。"""
    if label == "旧鳥取市計":
        return "旧鳥取市"
    match = re.fullmatch(r"旧?(.+)[町村]計", label)
    return f"{match[1]}町" if match else None


def build_tree(records: list[tuple[str, list]], where: str) -> tuple[list, list[tuple]]:
    """(名前, 値) の並びを (全市の値, [(地域, 値, [(町丁, 値)])]) にする。地域の行が無い表は地域の名前が None。
    町の和が地区の行・地域の行・全市の行と合うことを確かめる。"""
    areas: list[tuple] = []
    district: list[list[int]] = []
    towns: list[tuple] = []
    for name, values in records:
        if name == CITY_TOTAL:
            if areas and towns:
                raise ValueError(f"{where}: 地域の合計が無い町丁があります")
            tree = areas or [(None, None, towns)]
            if not _matches([v for _, _, members in tree for _, v in members], values):
                raise ValueError(f"{where}: 町丁の和が全市の行と合いません")
            return values, tree
        # 地区の合計の行には「国英地区」のように「計」が付かないものがある
        if not name.endswith(("計", "地区")):
            towns.append((name, values))
            district.append(values)
        elif area := _area_name(name):
            if not towns or not _matches([v for _, v in towns], values):
                raise ValueError(f"{where}: {area} の町丁の和が合計の行と合いません")
            areas.append((area, values, towns))
            towns, district = [], []
        else:
            if not district or not _matches(district, values):
                raise ValueError(f"{where}: {name} が町丁の和と合いません")
            district = []
    raise ValueError(f"{where}: {CITY_TOTAL} の行がありません")


def parse_town(rows: list[list], as_of: date, where: str) -> tuple[list[int], list[tuple]]:
    """町別世帯数・人口の 1 シート。値は世帯数・人口・男・女。"""
    head = next((i for i, row in enumerate(rows) if "男" in [_compact(c) for c in row]), None)
    if head is None or [_compact(c) for c in rows[head][2:5]] != ["計", "男", "女"]:
        raise ValueError(f"{where}: 見出しが想定と違います")
    records = []
    for index, raw in enumerate(rows[head + 1 :], head + 2):
        row = list(raw) + [""] * 5
        name = _compact(row[0])
        if not name:
            if any(_compact(c) for c in row):
                raise ValueError(f"{where} {index}行目: 町の名前がありません")
            continue
        records.append((name, [_integer(v) for v in row[1:5]]))
        if name == CITY_TOTAL:
            break
    if as_of == MISLABELED_DATE:
        records = [
            (MISLABELED_TOWNS[name], values) if name in MISLABELED_TOWNS and after == name else (name, values)
            for (name, values), (after, _) in zip(records, records[1:] + [("", [])])
        ]
    return build_tree(records, where)


# 2010-12-31 の合算した行は、男・女が町別世帯数・人口と合い、計の行だけが男女の和と違う。男女の和にする
WRONG_TOTAL_DATE = date(2010, 12, 31)
WRONG_TOTAL_ROWS = {"佐治町刈地・小原"}


# 2004-12-31 は、旧鳥取市の合計の行の名前が全市の行と同じ「鳥取市計」になっている
MISLABELED_AREA_DATE = date(2004, 12, 31)


# 2006-12-31 は、湖山町南一丁目の行が 0 で、二丁目から五丁目の行にひとつ前の丁目の値がある。
# 五丁目の値は町の行に無い（旧鳥取市の合計の行には含まれる）ので、階級は欠損にして、人口は合計の行との差にする
SHIFTED_DATE = date(2006, 12, 31)
SHIFTED_TOWNS = [f"湖山町南{n}丁目" for n in "一二三四五"]


def _unshift(records: list[tuple], where: str) -> list[tuple]:
    names = [name for name, _ in records]
    start = names.index(SHIFTED_TOWNS[0])
    end = start + len(SHIFTED_TOWNS) - 1
    area = names.index("旧鳥取市計")
    if names[start : end + 1] != SHIFTED_TOWNS or records[start][1][0][0] != 0 or area < end:
        raise ValueError(f"{where}: 湖山町南の行が想定と違います")
    shifted = [(names[i], records[i + 1][1]) for i in range(start, end)]
    others = records[:start] + shifted + records[end + 1 : area]
    last = tuple(
        [records[area][1][sex][0] - sum(sexes[sex][0] for _, sexes in others)] + [None] * len(AGE_BANDS)
        for sex in range(3)
    )
    return records[:start] + shifted + [(names[end], last)] + records[end + 1 :]


def parse_age(rows: list[list], as_of: date, where: str) -> dict[str, tuple]:
    """年齢別の表。区分（総数・男・女） -> (全市の値, [(地域, 値, [(町丁, 値)])])。
    値は人口と、AGE_BANDS の順の階級ごとの人口。階級を秘匿した町の階級は None。"""
    head, column = next(
        ((i, row_.index("町名")) for i, row in enumerate(rows) if "町名" in (row_ := [_compact(c) for c in row])),
        (None, None),
    )
    if head is None:
        raise ValueError(f"{where}: 見出しがありません")
    labels = [_compact(c) for c in rows[head]]
    paired = labels[column + 2] == "総数"
    records = (_paired_records if paired else _triple_records)(rows, head, column, labels, where)
    totals = [i for i, (name, _) in enumerate(records) if name == CITY_TOTAL]
    if as_of == MISLABELED_AREA_DATE and len(totals) == 2:
        records[totals[0]] = ("旧鳥取市計", records[totals[0]][1])
    # 地区の合計の行は取り込まない
    records = [(name, sexes) for name, sexes in records if not _is_district(name)]
    if as_of == SHIFTED_DATE:
        records = _unshift(records, where)
    records = _drop_merged(records, where)
    if as_of == WRONG_TOTAL_DATE:
        records = [
            (name, ([m + f for m, f in zip(sexes[1], sexes[2])], sexes[1], sexes[2]))
            if name in WRONG_TOTAL_ROWS
            else (name, sexes)
            for name, sexes in records
        ]
    for name, sexes in records:
        total, male, female = sexes
        if None in total:
            if male[0] + female[0] != total[0]:
                raise ValueError(f"{where}: {name} の男女の和が合いません")
            continue
        if [m + f for m, f in zip(male, female)] != total:
            raise ValueError(f"{where}: {name} の男女の和が合いません")
        if any(sum(values[1:]) != values[0] for values in sexes):
            raise ValueError(f"{where}: {name} の年齢の和が合いません")
    return {
        sex: build_tree([(name, sexes[i]) for name, sexes in records], f"{where} {sex}")
        for i, sex in enumerate(("総数", "男", "女"))
    }


def _is_district(name: str) -> bool:
    return name != CITY_TOTAL and name.endswith(("計", "地区")) and _area_name(name) is None


def merged_members(name: str) -> list[str]:
    """合算した行の名前（「福部町久志羅・中」）の町の名前（「福部町久志羅」「福部町中」）。"""
    first, *others = name.split("・")
    if not others:
        return []
    area = re.match(r".+?町", first)
    return [first, *((area[0] if area else "") + other for other in others)]


def _drop_merged(records: list[tuple], where: str) -> list[tuple]:
    """階級を秘匿して近くの町に合算した町は、合算した行（「A・B」）と B の行（人口だけ）の両方がある。
    B の人口は合算した行に含まれるので、B の行は除く。"""
    merged = {member for name, _ in records for member in merged_members(name)}
    for name, sexes in records:
        if name in merged and None not in sexes[0]:
            raise ValueError(f"{where}: 合算した行に含まれる町の階級が公表されています: {name}")
    return [(name, sexes) for name, sexes in records if name not in merged]


def _band_lows(labels: list[str], start: int, step: int, where: str) -> list[int]:
    """start 列目から step 列ごとの階級の見出しの下限。"""
    lows = []
    for column in range(start, len(labels), step):
        match = re.fullmatch(r"(\d+)(?:[~〜](\d+)|以上)", labels[column])
        if not match or (match[2] and int(match[2]) > 114) or int(match[1]) != 5 * len(lows):
            break
        lows.append(int(match[1]))
    if len(lows) < 21:
        raise ValueError(f"{where}: 年齢の階級が足りません: {lows}")
    return lows


def _bands(total, cells: list, broad: list = ()) -> list:
    """[人口, 0～4歳, …, 95～99歳, 100歳以上]。階級を秘匿した行（「秘匿」か、人口があるのに階級がすべて空欄）の階級は None。
    人口の欄も「秘匿」の行は、同じ行の 3 区分（0～14歳・15～64歳・65歳以上）の和を人口にする。"""
    texts = [_compact(c) for c in cells]
    if _compact(total) == "秘匿":
        total = sum(_integer(c) for c in broad)
        texts.append("秘匿")
    total = _integer(total)
    if "秘匿" in texts or (total and not any(texts)):
        if any(text not in ("", "秘匿", "0") for text in texts):
            raise ValueError(f"秘匿した行に階級の値があります: {cells}")
        return [total] + [None] * len(AGE_BANDS)
    counts = [_integer(c) for c in cells]
    return [total, *counts[:20], sum(counts[20:])]


def _triple_records(rows, head, column, labels, where) -> list[tuple]:
    """1 町 3 行（男・女・計）の表。"""
    first = column + 3
    count = len(_band_lows(labels, first, 1, where))
    broad = [labels.index(label) for label in ("0~14", "15~64", "65~")]
    records = []
    body = [list(row) + [""] * (first + count) for row in rows[head + 1 :]]
    index = 0
    while index < len(body):
        name = _compact(body[index][column])
        # 合算の注記だけの行と、見出しの 2 行目は飛ばす
        if not name or name.startswith("("):
            index += 1
            continue
        block = body[index : index + 3]
        notes = [_compact(row[column]) for row in block[1:]]
        if len(block) != 3 or any(note and not re.fullmatch(r"\((.+と)?合算\)", note) for note in notes):
            raise ValueError(f"{where}: {name} の行が 3 行ではありません")
        # 1 行目の人口の欄が「秘匿」の町は、2・3 行目の人口の欄が空欄なので、3 行とも 3 区分の和を人口にする
        hidden = _compact(block[0][column + 2]) == "秘匿"
        values = [
            _bands("秘匿" if hidden else row[column + 2], row[first : first + count], [row[c] for c in broad])
            for row in block
        ]
        # 秘匿した町は、1 行目だけに「秘匿」とある
        if any(None in v for v in values):
            values = [[v[0]] + [None] * len(AGE_BANDS) for v in values]
        male, female, total = values
        records.append((name, (total, male, female)))
        index += 3
    return records


def _paired_records(rows, head, column, labels, where) -> list[tuple]:
    """1 町 2 行の表（2001-03）。1 行目が総数・男・女と階級ごとの人口、2 行目が階級ごとの男・女。"""
    first = column + 5
    count = len(_band_lows(labels, first, 2, where))
    records = []
    body = [list(row) + [""] * (first + 2 * count) for row in rows[head + 2 :]]
    for upper, lower in zip(body, body[1:]):
        name = _compact(upper[column])
        if not name:
            continue
        if _compact(lower[column]):
            raise ValueError(f"{where}: {name} の行が 2 行ではありません")
        name = CITY_TOTAL if name == "総数" else name
        total = _bands(upper[column + 2], [upper[first + 2 * i] for i in range(count)])
        male, female = [
            _bands(
                upper[column + 3 + sex],
                [upper[first]] if None in total else [lower[first + 2 * i + sex] for i in range(count)],
            )
            for sex in (0, 1)
        ]
        records.append((name, (total, male, female)))
        if name == CITY_TOTAL:
            break
    return records


# ---- 行の組み立て ----


def _entries(tree: tuple, where: str) -> list[tuple[str, str, list[int]]]:
    """(行の区分, 名前, 値) を、全市、地域、その町丁の順に並べる。"""
    city, areas = tree
    entries = [(ROW_CITY, "", city)]
    for area, values, towns in areas:
        if area is not None:
            entries.append((ROW_AREA, area, values))
        entries += [(ROW_TOWN, name, v) for name, v in towns]
    names = [name for _, name, _ in entries]
    if len(set(names)) != len(names):
        duplicated = sorted({name for name in names if names.count(name) > 1})
        raise ValueError(f"{where}: 同じ名前の行が複数あります: {duplicated}")
    return entries


def _base_row(as_of: date, order: int, row_type: str, name: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": row_type,
        "street_address": name,
    }


def population_rows(tree: tuple, as_of: date, url: str, where: str) -> list[dict]:
    rows = []
    for order, (row_type, name, values) in enumerate(_entries(tree, where), 1):
        if values[2] + values[3] != values[1]:
            raise ValueError(f"{where}: {name or CITY_NAME} の男女の和が人口と合いません")
        rows.append(
            _base_row(as_of, order, row_type, name)
            | dict(zip(_VALUE_KEYS, map(str, values)))
            | {"source_url": url}
        )
    return rows


def _text(value: int | None) -> str:
    return "" if value is None else str(value)


def age_rows(trees: dict[str, tuple], population: list[dict], as_of: date, url: str, where: str) -> list[dict]:
    """trees は parse_age の結果。総数・男・女が、同じ時点の町別世帯数・人口と一致することも確かめる。"""
    tables = {}
    for sex, tree in trees.items():
        tables[sex] = {(row_type, name): values for row_type, name, values in _entries(tree, f"{where} {sex}")}
    for sex, column in (("総数", "population_total"), ("男", "population_male"), ("女", "population_female")):
        expected = {(r["row_type"], r["street_address"]): int(r[column]) for r in population}
        for row_type, name in tables[sex]:
            if members := merged_members(name):
                expected[row_type, name] = sum(expected.pop((row_type, member)) for member in members)
        actual = {key: values[0] for key, values in tables[sex].items()}
        if actual != expected:
            differences = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
            raise ValueError(f"{where} {sex}: 町別世帯数・人口と行か人数が合いません: {differences[:10]}")
    rows = []
    for order, key in enumerate(tables["総数"], 1):
        for index, (group, low, high) in enumerate([(AGE_TOTAL, None, None), *AGE_BANDS]):
            rows.append(
                _base_row(as_of, order, *key)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": _text(tables["総数"][key][index]),
                    "population_male": _text(tables["男"][key][index]),
                    "population_female": _text(tables["女"][key][index]),
                    "source_url": url,
                }
            )
    return rows


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    check_license(_get(LICENSE_PAGE).decode("utf-8"), LICENSE_PAGE)
    town_files = town_listing(_get(TOWN_PAGE).decode("utf-8"))
    age_pages = age_listing(_get(AGE_PAGE).decode("utf-8"))
    if not town_files or not age_pages:
        raise RuntimeError(f"ファイルが見つかりません: {TOWN_PAGE} / {AGE_PAGE}")
    refresh_from = max(town_files).year - REFRESH_YEARS + 1

    books: dict[str, tuple[dict, str]] = {}

    def book(url: str, cached: bool) -> dict:
        if url not in books:
            path = cache / url.rsplit("/", 1)[-1]
            status = _fetch_file(url, path, cached)
            books[url] = (read_book(path.read_bytes()), status)
        return books[url][0]

    def population(as_of: date) -> list[dict]:
        item = town_files[as_of]
        sheets = book(item["url"], not item["monthly"] and item["year"] < refresh_from)
        if as_of not in sheets:
            raise ValueError(f"{as_of}: シートがありません: {item['url']}")
        where = f"{as_of} 町別世帯数・人口"
        return population_rows(parse_town(sheets[as_of], as_of, where), as_of, item["url"], where)

    fetched_at = datetime.now(UTC).isoformat()
    entries, town_rows, by_age = [], [], []

    def record(kind: str, as_of: date, page: str, url: str, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": page,
                "url": url,
                "fetched_at": fetched_at,
                "status": books[url][1],
                "row_count": count,
            }
        )
        logger.info(f"  {as_of}: {kind} {count} rows")

    town_points = _select_points(town_files)
    for as_of in town_points:
        rows = population(as_of)
        town_rows += rows
        record("population", as_of, TOWN_PAGE, town_files[as_of]["url"], len(rows))
    for as_of in _select_points(age_pages):
        page = age_pages[as_of]
        url = age_file(_get(page).decode("utf-8"), page)
        sheets = book(url, as_of.year < refresh_from)
        if list(sheets) != [as_of]:
            raise ValueError(f"{as_of}: シートの日付が違います: {sorted(sheets)} {url}")
        where = f"{as_of} 年齢別"
        rows = age_rows(parse_age(sheets[as_of], as_of, where), population(as_of), as_of, url, where)
        by_age += rows
        record("age", as_of, page, url, len(rows))

    _write(dest / _OUTPUT_FILENAME, town_rows)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(town_rows)} rows, by_age: {len(by_age)} rows / {len(town_points)} points")
