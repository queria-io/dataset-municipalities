"""川崎市「町丁別世帯数・人口」「町丁別年齢別人口」のダウンロード。

川崎市のサイトの統計情報（クリエイティブ・コモンズ 表示 4.0 国際）から、住民基本台帳による町丁別の人口を取り込む。

- 「町丁別世帯数・人口」: 年ごとのページの下に、3月末・6月末・9月末・12月末の時点のページがある（1996年から。2004年までは3月末と9月末）。
  各ページに Excel があり、区ごとのシートに区の合計の行と町丁の行がある。年によって、全区を1ファイルにまとめたものと、
  区ごとのファイルに分けたものがある。2026年からは「町丁別の人口」のページに、世帯数・人口・年齢別人口を1つの Excel にまとめている。
- 「町丁別年齢別人口」: 同じ時点ごとのページに、町丁ごとの年齢（各歳・5歳階級）別・男女別の人口がある（1998年12月から）。
  年によって、管区（区役所・支所・出張所）ごとの Excel、区ごとの Excel、全区を1ファイルにまとめた Excel に分かれる。

取り込む時点は、各年の1月1日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。公開済みの時点にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い時点は取得済みのファイルを使う。

データソース: 川崎市 統計情報 人口・世帯数
https://www.city.kawasaki.jp/shisei/category/51-4-3-0-0-0-0-0-0-0.html
"""

import calendar
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.kawasaki.jp/"

# 町丁別世帯数・人口（令和7年まで）と、町丁別の人口（令和8年から。世帯数・人口・年齢別人口が1つの Excel）
POPULATION_INDEX = SITE + "shisei/category/51-4-3-5-0-0-0-0-0-0.html"
POPULATION_INDEX_2026 = SITE + "shisei/category/51-4-3-9-0-0-0-0-0-0.html"
# 町丁別年齢別人口（令和7年まで）
AGE_INDEX = SITE + "shisei/category/51-4-3-6-0-0-0-0-0-0.html"

# 取り込むのは商用利用と再配布が許諾された CC BY 4.0 のページだけ。ページにこの表示が無ければ止める
LICENSE_URL = "creativecommons.org/licenses/by/4.0"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同時に取得する時点の数と、同一ホストへの連続リクエストの間隔（秒）
WORKERS = 4
REQUEST_INTERVAL = 0.3

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "川崎区": "14131",
    "幸区": "14132",
    "中原区": "14133",
    "高津区": "14134",
    "多摩区": "14135",
    "宮前区": "14136",
    "麻生区": "14137",
}

ROW_WARD, ROW_TOWN = "区", "町丁"

_ERA_START = {"令和": 2018, "平成": 1988}

_KEYS = [
    "year",
    "as_of_date",
    "row_order",
    "city_code",
    "city_and_county",
    "row_type",
    "street_address",
    "household_total",
    "population_total",
    "population_male",
    "population_female",
    "source_url",
]

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


def _context() -> ssl.SSLContext | None:
    """川崎市のサイト（www.city.kawasaki.jp）の証明書は、ルートの GlobalSign Root R46 が既定のストアに無い環境で検証に失敗する。
    certifi があれば、その CA で検証する。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
        return resp.read()


def _text(url: str) -> str:
    return _get(url).decode("utf-8")


# ---- ページをたどって時点とファイルの URL を集める ----


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _as_of(label: str) -> date | None:
    """リンクの文言から集計時点（月末日）を返す。「令和7年町丁別世帯数・人口　12月末日現在」「町丁別年齢別人口(平成23年3月末日現在)」、「…(平成23年12月末現在)」（日が無い文言がある）、
    「平成16年…　10月1日現在(使用している数値は平成16年9月末日現在)」は括弧の中の末日を使う。月末日が無い文言は None。"""
    months = list(re.finditer(r"(\d{1,2})月末", label))
    if not months:
        return None
    last = months[-1]
    eras = list(re.finditer(r"(令和|平成)(元|\d+)年", label[: last.start()]))
    if not eras:
        return None
    era, number = eras[-1].groups()
    return _month_end(_ERA_START[era] + (1 if number == "元" else int(number)), int(last.group(1)))


def _links(page_url: str, html: str) -> list[tuple[str, str]]:
    """ページの (リンク先の URL, リンクの文言) を返す。"""
    found = []
    for href, label in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", label).replace("\u3000", " ")).strip()
        found.append((urljoin(page_url, href.replace("&amp;", "&")), text))
    return found


def _point_pages(index_url: str, keyword: str) -> dict[date, str]:
    """一覧のページから、年ごとのページをたどって 集計時点 -> 時点のページの URL を返す。
    keyword（「町丁別世帯数」「町丁別年齢別」「町丁別の人口」）を含み、月末日の付いたリンクが時点のページ。"""
    pages: dict[date, str] = {}
    category = re.match(r".*/(51-4-3-\d+)-", index_url).group(1)
    index_html = _text(index_url)
    queue = [index_url]
    for url, _ in _links(index_url, index_html):
        if re.search(rf"/{category}-\d+-0-0-0-0-0\.html$", url) and url not in queue:
            queue.append(url)
    for url in queue:
        html = index_html if url == index_url else _text(url)
        for page, label in _links(url, html):
            as_of = _as_of(label)
            # 時点のページは /170/page/ のほか、古い年は年のカテゴリの下のカテゴリページ
            if as_of is None or keyword not in label or not re.search(r"/(?:170/page|shisei/category)/", page):
                continue
            if page == index_url:
                continue
            if pages.setdefault(as_of, page) != page:
                raise RuntimeError(f"{as_of} のページが2つあります: {pages[as_of]} {page}")
    return pages


def _excel_urls(page_url: str, html: str) -> list[str]:
    """時点のページの Excel の URL を、ページに並ぶ順に返す（管区の対応表は除く）。"""
    urls: list[str] = []
    for url, _ in _links(page_url, html):
        path = url.split("?")[0].lower()
        if path.endswith((".xls", ".xlsx")) and "chouchou" not in path and url not in urls:
            urls.append(url)
    return urls


# ---- Excel を読む ----


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す。.xls は xlrd、.xlsx は openpyxl で読む。"""
    if path.suffix.lower() == ".xls":
        import xlrd

        book = xlrd.open_workbook(path)
        for sheet in book.sheets():
            yield sheet.name, [sheet.row_values(i) for i in range(sheet.nrows)]
    else:
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                yield sheet.title, [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            book.close()


def _compact(value) -> str:
    """空白（全角を含む）をすべて除いた文字列。区の名前や見出しの比較に使う。"""
    if value is None:
        return ""
    return re.sub(r"\s+", "", str(value))


# 原典の符号。「X」は人口数が特に少ない町丁の秘匿（近隣の町丁に合算）、「－」は皆無又は該当数値なし
_MARKS = {"X", "x", "Ｘ", "ｘ", "-", "－", "‐", "―", "", "…"}


def _number(value) -> str:
    """数値のセルを文字列にする。秘匿（X）・皆無（－）・空欄は空文字（dbt 側で NULL）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        raise ValueError(f"数値のセルが真偽値です: {value!r}")
    if isinstance(value, (int, float)):
        if float(value) != int(value):
            raise ValueError(f"整数でない数値です: {value!r}")
        return str(int(value))
    text = unicodedata.normalize("NFKC", str(value)).replace(",", "").strip()
    if text in _MARKS or unicodedata.normalize("NFKC", text) in _MARKS:
        return ""
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return text


def _town_name(value) -> str:
    """町丁の名前。空白を除き、NFKC で数字を半角にそろえる。
    原典は年によって「木月1丁目」と「木月１丁目」のように全角と半角を書き分けるため、同じ町丁を同じ名前にする。
    「ヶ」と「ケ」の違いなど、ほかの表記は原典のまま残す。"""
    return unicodedata.normalize("NFKC", _compact(value))


def _blank(value) -> bool:
    return value is None or str(value).strip() == ""


# 区役所・支所・出張所の合計の行（「区役所」「川崎区役所」「大師支所」「日吉出張所」）。町丁の行ではない
_OFFICE_RE = re.compile(r"(?:.*区)?役所|.+支所|.+出張所")


def _layout(rows: list[list]) -> tuple[int, int, int, int, int]:
    """見出しの行から (データの先頭行, 名前・世帯数・総数・男・女の列) を決める。

    年によって、町丁コードの列が左に付く、前年同月の人口などの列が右に付くので、見出しの文字で探す。
    男の列が見つかった行までが見出し。総数の列は男の左、女の列は男の右、世帯数の列は総数の左、名前の列は世帯数の左にある。
    """
    household = None
    for index, row in enumerate(rows[:12]):
        cells = [_compact(cell) for cell in row]
        if household is None and "世帯数" in cells:
            household = cells.index("世帯数")
        if "男" in cells:
            male = cells.index("男")
            if cells[male + 1 : male + 2] != ["女"]:
                raise ValueError(f"男の右が女ではありません: {cells}")
            if household != male - 2 or household < 1:
                raise ValueError(f"世帯数の列が総数の左ではありません（世帯数 {household}、男 {male}）")
            return index + 1, household - 1, household, male, male + 1
    raise ValueError("世帯数と男・女の見出しが見つかりません")


def _parse_ward_sheet(rows: list[list], ward: str) -> list[dict]:
    """区のシートを (階層, 名前, 値) の行にする。階層は ward（区の合計）・office（区役所・支所・出張所の合計）・town（町丁）。
    名前は空白を除いた値で、区役所の行は区の名前を付けた形（川崎区役所）にそろえる。値は世帯数・人口・男・女。"""
    first, name_col, household, male, female = _layout(rows)
    total = male - 1
    parsed = []
    for row in rows[first:]:
        row = list(row) + [None] * (female + 1 - len(row))
        name = _town_name(row[name_col])
        if not name:
            continue
        values = [row[household], row[total], row[male], row[female]]
        if not parsed:
            # 2018年12月の麻生区のシートは、区の合計の行が「麻生区」ではなく「麻生区役所」になっている（麻生区は区役所だけで、値は区の合計）
            if name not in (ward, ward + "役所"):
                raise ValueError(f"{ward}: シートの先頭の行が {name!r} です")
            level, name = "ward", ward
        elif name == ward:
            raise ValueError(f"{ward}: 区の合計の行が2行あります")
        elif _OFFICE_RE.fullmatch(name):
            level, name = "office", (ward + "役所" if name == "区役所" else name)
        elif all(_blank(value) for value in values):
            continue  # 表の下の注記など（数値の列が空）
        else:
            level = "town"
        parsed.append({"level": level, "name": name, "values": [_number(v) for v in values]})
    if not parsed:
        raise ValueError(f"{ward}: 行がありません")
    return parsed


def _modern_table(sheets: list[tuple[str, list[list]]], prefix: str) -> list[list] | None:
    """2026年からの Excel は「1_管区別一覧」「2_町丁別世帯数・人口」「3_町丁別年齢別人口」の3シート。prefix（「2_」「3_」）のシートの行を返す。"""
    return next((rows for name, rows in sheets if name.startswith(prefix)), None)


def _modern_columns(sheet: list[list], need: list[str]) -> dict[str, int]:
    head = [_compact(cell) for cell in sheet[0]]
    missing = [key for key in need if key not in head]
    if missing:
        raise ValueError(f"見出しが足りません: {missing}")
    return {key: head.index(key) for key in need}


def _parse_modern(sheet: list[list]) -> dict[str, list[dict]]:
    """2026年からの Excel の「2_町丁別世帯数・人口」を、区 -> 行 の形にする（_parse_ward_sheet と同じ並び。管区の行の次にその管区の町丁）。
    区分コードは 0 市計・1 行政区計・2 管区計・3 町丁計。区は行政区名で決める（行政区コードは宮前区と多摩区が入れ替わっている）。"""
    col = _modern_columns(sheet, ["行政区名", "区分コード", "管区名", "町丁名", "世帯数", "人口（計）", "人口（男）", "人口（女）"])
    wards: dict[str, dict] = {ward: {"ward": None, "offices": {}, "towns": {}} for ward in WARD_CODES}
    for row in sheet[1:]:
        if all(_blank(cell) for cell in row):
            continue
        ward, kind = _compact(row[col["行政区名"]]), int(row[col["区分コード"]])
        if kind == 0:  # 市計
            continue
        if ward not in wards:
            raise ValueError(f"区として読めません: {ward!r}")
        office = _town_name(row[col["管区名"]])
        values = [_number(row[col[key]]) for key in ("世帯数", "人口（計）", "人口（男）", "人口（女）")]
        entry = {"values": values}
        if kind == 1:
            wards[ward]["ward"] = {"level": "ward", "name": ward, **entry}
        elif kind == 2:
            wards[ward]["offices"][office] = {"level": "office", "name": office, **entry}
        elif kind == 3:
            wards[ward]["towns"].setdefault(office, []).append(
                {"level": "town", "name": _town_name(row[col["町丁名"]]), **entry}
            )
        else:
            raise ValueError(f"想定外の区分コードです: {kind}")
    parsed = {}
    for ward, group in wards.items():
        if group["ward"] is None or set(group["towns"]) - set(group["offices"]):
            raise ValueError(f"{ward}: 区の合計か管区の行がありません")
        parsed[ward] = [group["ward"]]
        for office, row in group["offices"].items():
            parsed[ward] += [row, *group["towns"].get(office, [])]
    return parsed


def _check_offices(ward: str, parsed: list[dict]) -> None:
    """区役所・支所・出張所の合計の行がある区は、行の並びが 区 → 管区 → その町丁… になっていて、
    管区の和が区に、町丁の和が管区に合うことを確かめる（読み方を誤ると合わない）。秘匿（X）の町丁は近隣に合算されている。"""
    offices = [row for row in parsed if row["level"] == "office"]
    if not offices:
        return
    # 管区の行は、そこに属する町丁の行より前にある。次の管区の行が来るまでが、その管区の町丁
    sums = None
    current = None
    for row in parsed:
        if row["level"] == "office":
            if current is not None:
                _compare(ward, current, sums)
            current, sums = row, [0, 0, 0, 0]
        elif row["level"] == "town":
            if current is None:
                raise ValueError(f"{ward}: 管区の行より前に町丁 {row['name']!r} があります")
            for i, value in enumerate(row["values"]):
                sums[i] += int(value or 0)
    _compare(ward, current, sums)


def _compare(ward: str, office: dict, sums: list[int]) -> None:
    if [int(value or 0) for value in office["values"]] != sums:
        raise ValueError(f"{ward} {office['name']}: 町丁の和 {sums} が管区の行 {office['values']} と合いません")


def _records(as_of: date, parsed: dict[str, list[dict]], urls: dict[str, str]) -> list[dict]:
    """区ごとの行から、標準キーの行を区の順に作る。区役所・支所・出張所の合計の行は取り込まない。"""
    records = []
    for ward, code in WARD_CODES.items():
        for row in parsed[ward]:
            if row["level"] == "office":
                continue
            values = row["values"]
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": code,
                    "city_and_county": ward,
                    "row_type": ROW_WARD if row["level"] == "ward" else ROW_TOWN,
                    "street_address": "" if row["level"] == "ward" else row["name"],
                    "household_total": values[0],
                    "population_total": values[1],
                    "population_male": values[2],
                    "population_female": values[3],
                    "source_url": urls[ward],
                }
            )
    return records


def _parse_point(files) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """時点の Excel（URL とパスを順に返すもの）から、区 -> 行 と 区 -> 出典の URL を返す。
    ページに並ぶ順に読み、7区がそろったところで止める（全区を1ファイルにまとめたものがあれば、それで足りる）。"""
    parsed: dict[str, list[dict]] = {}
    urls: dict[str, str] = {}
    for url, path in files:
        sheets = list(_sheets(path))
        modern = _modern_table(sheets, "2_")
        if modern is not None:
            found = _parse_modern(modern)
        else:
            found = {
                _compact(name): _parse_ward_sheet(rows, _compact(name))
                for name, rows in sheets
                if _compact(name) in WARD_CODES
            }
        for ward, rows in found.items():
            if ward not in parsed:
                parsed[ward] = rows
                urls[ward] = url
        if len(parsed) == len(WARD_CODES):
            break
    if len(parsed) != len(WARD_CODES):
        raise ValueError(f"7区がそろいません: {sorted(parsed)}")
    for ward, rows in parsed.items():
        _check_offices(ward, rows)
    return parsed, urls


def parse_population(as_of: date, files) -> list[dict]:
    """時点の Excel（URL とパスを順に返すもの）から、町丁別の世帯数と人口の行（標準キー）を作る。"""
    parsed, urls = _parse_point(files)
    return [{key: record[key] for key in _KEYS} for record in _records(as_of, parsed, urls)]


# ---- 年齢別 ----

# 川崎市の区の番号（町丁コードの1桁目、区の合計のブロックのコードと同じ）。全国地方公共団体コードの順とは、宮前区と多摩区が逆
_WARD_BY_DIGIT = {1: "川崎区", 2: "幸区", 3: "中原区", 4: "高津区", 5: "宮前区", 6: "多摩区", 7: "麻生区"}

_BAND_RE = re.compile(r"^(\d+)歳?[~\-](?:(\d+)歳?)?$")

# 5歳階級（0〜4歳 … 95〜99歳）と、100歳以上にまとめる階級
_AGE_BANDS = [(low, low + 4) for low in range(0, 100, 5)]
TOP_BAND = (100, None)
TOTAL_LABEL = "総数"
UNKNOWN_LABEL = "年齢不詳"
_AGE_KEYS = [
    "year",
    "as_of_date",
    "row_order",
    "city_code",
    "city_and_county",
    "row_type",
    "street_address",
    "age_group",
    "age_from",
    "age_to",
    "population_total",
    "population_male",
    "population_female",
    "source_url",
]


def _band(label) -> tuple[int, int | None] | None:
    """階級の見出しを (下限, 上限) にする。「0～4歳」「 5～9歳」「115歳～」「115～」が5歳階級で、上限が無いのは115歳以上だけ。
    「0～14歳」「15～64歳」「65歳～」などの年齢3区分と、各歳の「119歳～」は None。"""
    if not isinstance(label, str):
        return None
    match = _BAND_RE.match(unicodedata.normalize("NFKC", label).replace(" ", ""))
    if not match:
        return None
    low = int(match.group(1))
    high = int(match.group(2)) if match.group(2) else None
    if low % 5:
        return None
    if high is None:
        return (low, None) if low >= 115 else None
    return (low, high) if high == low + 4 else None


_CODE_RE = re.compile(r"^\d+(?:[・･]\d+)*$")


def _head_code(cell) -> int | None:
    """ブロックの先頭の行のコード。数値のほか、2005年3月末から2008年3月末の中原区の木月住吉町は「30025・30085」（2つのコードを中黒でつないだ文字列）。
    つないだコードは、最初のコードを使う。"""
    if isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        return int(cell)
    if isinstance(cell, str) and _CODE_RE.match(cell.strip()):
        return int(re.split(r"[・･]", cell.strip())[0])
    return None


def _is_head(row: list) -> bool:
    """町丁（区・管区）ごとのブロックの先頭の行。[コード, 名前, '', ''...]。各歳の行は2列目が数値なので当たらない。"""
    cells = list(row) + [None] * (4 - len(row))
    return (
        _head_code(cells[0]) is not None
        and isinstance(cells[1], str)
        and cells[1].strip() != ""
        and _blank(cells[2])
        and _blank(cells[3])
    )


def _int(value) -> int | None:
    """人口のセル。秘匿（X）や皆無（－）の符号は None。"""
    text = _number(value)
    return None if text == "" else int(text)


def _sum(values) -> int | None:
    """秘匿が1つでもあれば None。"""
    return None if any(value is None for value in values) else sum(values)


def _block_groups(groups: dict, where: str) -> dict:
    """5歳階級ごとの (男, 女, 計) を、0〜4歳 … 95〜99歳 と 100歳以上（100〜104歳以上の合計）にまとめる。"""
    result = {}
    for band in _AGE_BANDS:
        if band not in groups:
            raise ValueError(f"{where}: {band[0]}～{band[1]}歳の行がありません")
        result[band] = groups[band]
    top = [value for (low, _), value in groups.items() if low >= TOP_BAND[0]]
    if not top:
        raise ValueError(f"{where}: 100歳以上の行がありません")
    result[TOP_BAND] = tuple(_sum(values) for values in zip(*top))
    return result


def _age_blocks(rows: list[list]):
    """年齢別のシートを、ブロックごとの {code, name, groups, total} にして返す。
    ブロックは [コード, 名前] の行、見出しの行、階級と各歳の行、年齢3区分の行、（年齢不詳の行）、「合計」の行の並び。
    年齢不詳の行は2004年6月までのファイルにあり、合計に含まれる。
    各行に男・女・計の3列が (年齢, 男, 女, 計) × 3 組並ぶ。階級の行の値だけを読み、各歳と年齢3区分は読まない。"""
    index = 0
    while index < len(rows):
        row = rows[index]
        if not _is_head(row):
            # 先頭の行が読めないまま見出しの行（「年齢」）に当たったら、ブロックを読み落とすので止める
            if _compact(row[0] if row else None) == "年齢":
                raise ValueError(f"ブロックの先頭の行が読めません: {rows[index - 1][:4] if index else None}")
            index += 1
            continue
        code, name = _head_code(row[0]), _town_name(row[1])
        where = f"{name}({code})"
        groups, total, unknown = {}, None, None
        index += 1
        while index < len(rows) and not _is_head(rows[index]) and total is None:
            cells = list(rows[index]) + [None] * (12 - len(rows[index]))
            for start in (0, 4, 8):
                label = cells[start]
                if _compact(label) == "合計":
                    total = tuple(_int(cells[start + i]) for i in (1, 2, 3))
                elif _compact(label) == UNKNOWN_LABEL:
                    unknown = tuple(_int(cells[start + i]) for i in (1, 2, 3))
                elif (band := _band(label)) is not None:
                    groups[band] = tuple(_int(cells[start + i]) for i in (1, 2, 3))
            index += 1
        if total is None:
            raise ValueError(f"{where}: 合計の行がありません")
        yield {"code": code, "name": name, "groups": _block_groups(groups, where), "unknown": unknown, "total": total}


# 管区が区役所だけの区（中原区・麻生区）は、管区の合計が区の合計と同じ。1999年12月と2019年12月の麻生区の合計は、区ではなく管区のコード（70）で出ている
_SINGLE_OFFICE_WARDS = {30: "中原区", 70: "麻生区"}


def _legacy_blocks(rows: list[list]) -> list[dict]:
    """ブロックのコードから、区（1〜7）・管区（2桁）・町丁（5桁）に分ける。全市（0）と、区の合計と重ならない管区は読み捨てる。"""
    blocks = []
    for block in _age_blocks(rows):
        code = block["code"]
        if code == 0 or (10 <= code < 1000 and code not in _SINGLE_OFFICE_WARDS):
            continue
        if code < 1000:
            ward = _WARD_BY_DIGIT[code] if code < 10 else _SINGLE_OFFICE_WARDS[code]
            if not block["name"].startswith(ward[:-1]):
                raise ValueError(f"区のコード {code} の名前が {block['name']!r} です")
            blocks.append({**block, "ward": ward, "level": "ward", "name": ward})
        else:
            blocks.append({**block, "ward": _WARD_BY_DIGIT[code // 10000], "level": "town"})
    return blocks


def _modern_age_blocks(sheet: list[list]) -> list[dict]:
    """2026年からの Excel の「3_町丁別年齢別人口」（各歳）を、階級のブロックにまとめる。"""
    col = _modern_columns(sheet, ["行政区名", "区分コード", "町丁コード", "町丁名", "年齢", "人口（計）", "人口（男）", "人口（女）"])
    blocks: dict[tuple, dict] = {}
    for row in sheet[1:]:
        if all(_blank(cell) for cell in row):
            continue
        kind = int(row[col["区分コード"]])
        if kind not in (1, 3):  # 市計・管区計は読み捨てる
            continue
        ward = _compact(row[col["行政区名"]])
        if ward not in WARD_CODES:
            raise ValueError(f"区として読めません: {ward!r}")
        key = (kind, ward, row[col["町丁コード"]])
        name = ward if kind == 1 else _town_name(row[col["町丁名"]])
        block = blocks.setdefault(
            key, {"ward": ward, "level": "ward" if kind == 1 else "town", "name": name, "code": row[col["町丁コード"]], "ages": {}}
        )
        age = int(row[col["年齢"]])
        if age in block["ages"]:
            raise ValueError(f"{name}: {age}歳が2行あります")
        block["ages"][age] = tuple(_int(row[col[k]]) for k in ("人口（男）", "人口（女）", "人口（計）"))
    result = []
    for block in blocks.values():
        ages = block.pop("ages")
        if sorted(ages) != list(range(120)):
            raise ValueError(f"{block['name']}: 0〜119歳がそろっていません")
        groups = {}
        for age, values in ages.items():
            band = (age // 5 * 5, age // 5 * 5 + 4) if age < 100 else (age // 5 * 5, None)
            groups[band] = tuple(_sum([a, b]) for a, b in zip(groups.get(band, (0, 0, 0)), values))
        block["groups"] = _block_groups(groups, block["name"])
        block["unknown"] = None
        block["total"] = tuple(_sum([values[i] for values in ages.values()]) for i in range(3))
        result.append(block)
    return result


def _age_records(as_of: date, blocks: dict[tuple, dict], urls: dict[tuple, str]) -> list[dict]:
    """区・町丁のブロックから、標準キーの行を区の順に作る。1ブロックが 5歳階級・100歳以上・総数 の22行。row_order は区・町丁の順番。"""
    records = []
    order = 0
    for ward, code in WARD_CODES.items():
        mine = [key for key in blocks if blocks[key]["ward"] == ward]
        mine.sort(key=lambda key: blocks[key]["level"] != "ward")  # 区の行が先。町丁は読んだ順
        for key in mine:
            block = blocks[key]
            order += 1
            rows = [
                (f"{low}～{high}歳" if high is not None else f"{low}歳以上", low, high, values)
                for (low, high), values in block["groups"].items()
            ]
            if block["unknown"] is not None:
                rows.append((UNKNOWN_LABEL, None, None, block["unknown"]))
            rows.append((TOTAL_LABEL, None, None, block["total"]))
            for label, low, high, (male, female, total) in rows:
                records.append(
                    {
                        "year": str(as_of.year),
                        "as_of_date": as_of.isoformat(),
                        "row_order": order,
                        "city_code": code,
                        "city_and_county": ward,
                        "row_type": ROW_WARD if block["level"] == "ward" else ROW_TOWN,
                        "street_address": "" if block["level"] == "ward" else block["name"],
                        "age_group": label,
                        "age_from": "" if low is None else str(low),
                        "age_to": "" if high is None else str(high),
                        "population_total": "" if total is None else str(total),
                        "population_male": "" if male is None else str(male),
                        "population_female": "" if female is None else str(female),
                        "source_url": urls[key],
                    }
                )
    return records


def _add_blocks(first: dict, second: dict) -> dict:
    """同じ名前の2つのブロックを足す。秘匿（None）が1つでもある値は None。"""
    unknown = [value for value in (first["unknown"], second["unknown"]) if value is not None]
    return {
        **first,
        "groups": {band: tuple(_sum(pair) for pair in zip(first["groups"][band], second["groups"][band])) for band in first["groups"]},
        "unknown": tuple(_sum(pair) for pair in zip(*unknown)) if unknown else None,
        "total": tuple(_sum(pair) for pair in zip(first["total"], second["total"])),
    }


def _parse_age_point(files) -> tuple[dict[tuple, dict], dict[tuple, str]]:
    """時点の Excel から、区・町丁のブロックを (区, 級, 名前, 通し番号) -> ブロック に集める。
    同じコードのブロックが複数のファイルにあれば、先に読んだほうを使う。
    名前が同じでコードが違うブロックは、同じ町丁の2つのコードなので足して1つにする
    （2004年12月末までの中原区の木月住吉町（30025・30085）と木月伊勢町（30023・30082））。"""
    blocks: dict[tuple, dict] = {}
    urls: dict[tuple, str] = {}
    seen: set = set()
    keys: dict[tuple, tuple] = {}
    for url, path in files:
        sheets = list(_sheets(path))
        modern = _modern_table(sheets, "3_")
        found = []
        if modern is not None:
            found = _modern_age_blocks(modern)
        else:
            for _, rows in sheets:
                found += _legacy_blocks(rows)
        for block in found:
            # 区の合計は、区のコード（1〜7）と管区のコード（30・70）で同じ値が出るので、最初の1つだけを使う
            ident = (block["ward"], block["level"], block["code"] if block["level"] == "town" else None)
            if ident in seen:
                continue
            seen.add(ident)
            name_key = (block["ward"], block["level"], block["name"])
            if name_key in keys:
                blocks[keys[name_key]] = _add_blocks(blocks[keys[name_key]], block)
                continue
            key = (*name_key, len(blocks))
            keys[name_key] = key
            blocks[key] = block
            urls[key] = url
    wards = {block["ward"] for block in blocks.values() if block["level"] == "ward"}
    if wards != set(WARD_CODES):
        raise ValueError(f"7区の合計の行がそろいません: {sorted(wards)}")
    return blocks, urls


def parse_age(as_of: date, files) -> list[dict]:
    """時点の Excel（URL とパスを順に返すもの）から、町丁別・年齢階級別の人口の行（標準キー）を作る。"""
    blocks, urls = _parse_age_point(files)
    return _age_records(as_of, blocks, urls)


# ---- 取得 ----


def _cache_path(cache: Path, url: str) -> Path:
    """取得したファイルの置き場。ファイル名は時点ごとに違うが、ページの番号を付けて重なりを避ける。"""
    parts = url.split("?")[0].split("/")
    return cache / f"{parts[-2]}_{parts[-1]}"


class _Fetcher:
    """Excel を取得してキャッシュに置く。直近の時点は毎回取得し直す。同じ実行の中では、同じファイルを2度取得しない。"""

    def __init__(self, cache: Path, refresh_from: date):
        self.cache = cache
        self.refresh_from = refresh_from
        self.done: set[str] = set()
        self.lock = threading.Lock()

    def get(self, url: str, as_of: date) -> tuple[Path, str]:
        path = _cache_path(self.cache, url)
        with self.lock:
            fresh = url in self.done
            self.done.add(url)
        if fresh or (path.exists() and as_of < self.refresh_from):
            return path, "cached"
        temporary = path.with_suffix(path.suffix + ".part")
        temporary.write_bytes(_get(url))
        temporary.replace(path)
        return path, "downloaded"


def _page_urls(pages: dict[date, str]) -> dict[date, tuple[str, list[str]]]:
    """時点のページごとに、利用条件（CC BY 4.0）の表示を確かめ、Excel の URL を集める。"""

    def one(item):
        as_of, page = item
        html = _text(page)
        if LICENSE_URL not in html:
            raise RuntimeError(f"{page}: クリエイティブ・コモンズ 表示 4.0 の表示がありません")
        return as_of, (page, _excel_urls(page, html))

    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(pool.map(one, pages.items()))


# 年齢別の Excel: 区の合計（kawa・sai・naka・taka・miya・tama・asa）、管区ごとの町丁（…cho）、全区をまとめたもの（all）。
# 管区の合計（kawaku・dai など）と全市（city）は読まない
_AGE_FILE_RE = re.compile(r"(?:all|cho|kawa|sai|naka|taka|miya|tama|asa)\.xlsx?$", re.I)


def _age_urls(urls: list[str]) -> list[str]:
    return [url for url in urls if _AGE_FILE_RE.search(url.split("?")[0]) or "tyobetsu" in url]


def _select_points(pages: dict[date, str]) -> dict[date, str]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。
    推計では1月1日に最も近い時点しか使わず、全時点の取得は CI の時間とディスクを使いすぎるため。"""
    selected = {}
    for year in range(min(pages).year, max(pages).year + 2):
        january = date(year, 1, 1)
        nearest = min(pages, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected[nearest] = pages[nearest]
    selected[max(pages)] = pages[max(pages)]
    return dict(sorted(selected.items()))


def population_points() -> dict[date, str]:
    """町丁別世帯数・人口の 集計時点 -> ページ の URL（1996年から最新まで）。"""
    pages = _point_pages(POPULATION_INDEX, "町丁別世帯数")
    pages.update(_point_pages(POPULATION_INDEX_2026, "町丁別の人口"))
    return dict(sorted(pages.items()))


def age_points() -> dict[date, str]:
    """町丁別年齢別人口の 集計時点 -> ページ の URL（1998年12月から最新まで）。
    2026年からは世帯数・人口と同じ Excel（「3_町丁別年齢別人口」のシート）なので、同じページを使う。"""
    pages = _point_pages(AGE_INDEX, "町丁別年齢別")
    pages.update(_point_pages(POPULATION_INDEX_2026, "町丁別の人口"))
    return dict(sorted(pages.items()))


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _run(kind: str, pages: dict[date, str], select, parse, fetcher: _Fetcher, fetched_at: str):
    """時点ごとに Excel を取得して parse し、(行, source.ndjson の行) を返す。"""
    sources = _page_urls(pages)

    def one(as_of: date):
        page, urls = sources[as_of]
        files, statuses = [], []
        for url in select(urls):
            path, status = fetcher.get(url, as_of)
            files.append((url, path))
            statuses.append(status)
        if not files:
            raise RuntimeError(f"{page}: Excel のリンクがありません")
        return as_of, page, files, statuses, parse(as_of, files)

    rows, entries = [], []
    with ThreadPoolExecutor(WORKERS) as pool:
        for as_of, page, files, statuses, parsed in pool.map(one, sorted(pages)):
            rows.extend(parsed)
            for (url, _), status in zip(files, statuses):
                entries.append(
                    {
                        "kind": kind,
                        "as_of_date": as_of.isoformat(),
                        "page": page,
                        "url": url,
                        "fetched_at": fetched_at,
                        "status": status,
                        "row_count": len(parsed),
                    }
                )
            logger.info(f"  {kind} {as_of}: {len(parsed)} rows")
    return rows, entries


def download_town_population(dest_dir: str) -> None:
    """各時点の Excel を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "excel"
    cache.mkdir(parents=True, exist_ok=True)

    population_pages, age_pages = population_points(), age_points()
    if not population_pages or not age_pages:
        raise RuntimeError(f"時点のページが見つかりません: {POPULATION_INDEX} {AGE_INDEX}")
    population_pages, age_pages = _select_points(population_pages), _select_points(age_pages)
    latest = max(population_pages)
    fetcher = _Fetcher(cache, date(latest.year - REFRESH_YEARS + 1, 1, 1))
    fetched_at = datetime.now(UTC).isoformat()
    logger.info(f"  population points: {len(population_pages)} ({min(population_pages)} - {latest})")
    logger.info(f"  age points: {len(age_pages)} ({min(age_pages)} - {max(age_pages)})")

    population, entries = _run("population", population_pages, lambda urls: urls, parse_population, fetcher, fetched_at)
    _write(dest / _OUTPUT_FILENAME, population)
    ages, age_entries = _run("age", age_pages, _age_urls, parse_age, fetcher, fetched_at)
    _write(dest / _AGE_OUTPUT_FILENAME, ages)
    _write(dest / _SOURCE_FILENAME, entries + age_entries)

    logger.info(f"  town_population: {len(population)} rows / {len(population_pages)} points")
    logger.info(f"  town_population_by_age: {len(ages)} rows / {len(age_pages)} points")
