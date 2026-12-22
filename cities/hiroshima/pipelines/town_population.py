"""広島市「人口・世帯数（町丁目別）」「年齢別人口（町丁目別）」「人口・世帯数（区役所・出張所別）」のダウンロード。

広島市のサイトの統計情報（広島市オープンデータ利用規約、CC BY）から、住民基本台帳による町丁目別の人口を取り込む。

- 「人口・世帯数（町丁目別）」: 2005 年 1 月末から毎月末の Excel があり、2010 年 1 月末からは CSV もある。
  2009 年までの Excel は区ごとのシートに区の合計の行（「中　区　計」）と町丁目の行があり、2010 年からの CSV は
  1 行が 1 町丁目で、区の合計の行は無い。
- 「人口・世帯数（区役所・出張所別）」: 2010 年 1 月末からの CSV にある区の合計の行（所管が「計」）を、CSV の年の区の合計に使う。
- 「年齢別人口（町丁目別）」: 2003 年 3 月末から 3・6・9・12 月末の Excel があり、2010 年からは CSV もある。
  町丁目ごとに男女計・男・女の 3 行で、1 歳ごとの人口（100 歳以上、2023 年から 105 歳以上）が列に並ぶ。区の合計の行は無い。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
公開済みの時点にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、それより古い時点は取得済みのファイルを使う。

人口が少ない町丁目は、原典の CSV（2018 年から）で秘匿される。秘匿された町丁目（秘匿区分 *）の値は x で、近隣の町丁目（秘匿区分 @）に
合算されている。値は NULL にする。

データソース: 広島市 統計情報 住民基本台帳による人口
https://www.city.hiroshima.lg.jp/shisei/toukei/1027844/1027845/1027846/index.html
"""

import calendar
import csv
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
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.hiroshima.lg.jp/"

POPULATION_PAGE = SITE + "shisei/toukei/1027844/1027845/1027846/1038151/index.html"
AGE_PAGE = SITE + "shisei/toukei/1027844/1027845/1027846/1008698.html"
WARD_PAGE = SITE + "shisei/toukei/1027844/1027845/1027846/1037045/index.html"

# 取り込むのは商用利用と再配布が許諾された CC BY のページだけ。ページにこの表示が無ければ止める（NFKC で比べる）
LICENSE_MARK = "CC-BY"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同時に取得する時点の数と、同一ホストへの連続リクエストの間隔（秒）
WORKERS = 4
REQUEST_INTERVAL = 0.3

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "中区": "34101",
    "東区": "34102",
    "南区": "34103",
    "西区": "34104",
    "安佐南区": "34105",
    "安佐北区": "34106",
    "安芸区": "34107",
    "佐伯区": "34108",
}

ROW_WARD, ROW_TOWN = "区", "町丁目"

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

# 列の見出し（年によって違う）。見出しの文字で列を決め、無ければ止める
_POPULATION_COLUMNS = {
    "household_total": ["世帯（総数）:世帯", "世帯数:世帯"],
    "population_total": ["人口（総数計）:人", "人口:人"],
    "population_male": ["人口（総数男）:人", "男:人"],
    "population_female": ["人口（総数女）:人", "女:人"],
}
_WARD_COLUMNS = {
    "household_total": ["世帯（計）", "住民基本台帳人口（世帯数）"],
    "population_total": ["総数（計）", "住民基本台帳人口（人口）"],
    "population_male": ["男（計）", "住民基本台帳人口（男）"],
    "population_female": ["女（計）", "住民基本台帳人口（女）"],
}
_EXCEL_COLUMNS = {
    "household_total": "世帯数:世帯",
    "population_total": "人口:人",
    "population_male": "男:人",
    "population_female": "女:人",
}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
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
    """リンクの文言から集計時点（月末日）を返す。「令和7年12月末現在 （CSV 845.7KB）」「平成元年…」。月末の文言が無ければ None。"""
    match = re.search(r"(令和|平成)(元|\d+)年(\d{1,2})月末", unicodedata.normalize("NFKC", label))
    if not match:
        return None
    era, number, month = match.groups()
    return _month_end(_ERA_START[era] + (1 if number == "元" else int(number)), int(month))


def _links(page_url: str, html: str) -> list[tuple[str, str]]:
    """ページの (リンク先の URL, リンクの文言) を返す。"""
    found = []
    for href, label in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", label).replace("\u3000", " ")).strip()
        found.append((urljoin(page_url, href.replace("&amp;", "&")), text))
    return found


def _check_license(page_url: str, html: str) -> None:
    if LICENSE_MARK not in unicodedata.normalize("NFKC", html):
        raise RuntimeError(f"{page_url}: {LICENSE_MARK} のライセンス表示がありません")


def _files(page_url: str) -> dict[date, dict[str, str]]:
    """一覧のページから、集計時点 -> {"csv": URL, "excel": URL} を返す。ライセンスの表示が無ければ止める。"""
    html = _text(page_url)
    _check_license(page_url, html)
    found: dict[date, dict[str, str]] = {}
    for url, label in _links(page_url, html):
        as_of = _as_of(label)
        if as_of is None or "_res/projects" not in url:
            continue
        kind = "csv" if "CSV" in label else "excel" if "Excel" in label else None
        if kind is None:
            continue
        if kind in found.setdefault(as_of, {}):
            raise RuntimeError(f"{page_url}: {as_of} の {kind} が重複しています")
        found[as_of][kind] = url
    return dict(sorted(found.items()))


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


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _number(value) -> str:
    """数値のセルを整数の文字列にする。空欄・x（秘匿）・「-」（なし）は空文字（NULL）。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return str(int(value))
    text = _compact(value).replace(",", "")
    if text.lower() in ("", "x", "-", "−", "－"):
        return ""
    if not re.fullmatch(r"\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return str(int(float(text)))


# 年齢別人口の CSV で、町丁目の名前の外字（私用領域の文字）になっている字。「曙一丁目」が「（外字）一丁目」と書かれる
_GAIJI = {"\ue02b": "曙"}


def _town_name(value) -> str:
    """町丁目の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。
    外字は _GAIJI で字にし、_GAIJI に無い外字や制御文字があれば止める。"""
    name = "".join(_GAIJI.get(ch, ch) for ch in _compact(value))
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(f"町丁目の名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
    return name


def _ward(name, where: str) -> str:
    ward = _compact(name)
    if ward not in WARD_CODES:
        raise ValueError(f"{where}: 区として読めません: {name!r}")
    return ward


def _csv_rows(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    return list(csv.reader(io.StringIO(text)))


def _csv_header(rows: list[list[str]], where: str) -> tuple[list[str], list[list[str]]]:
    """見出しの行（先頭のセルが「年」）と、その下の空でない行。"""
    for index, row in enumerate(rows):
        if row and row[0] == "年":
            return [cell.strip() for cell in row], [r for r in rows[index + 1 :] if any(c.strip() for c in r)]
    raise ValueError(f"{where}: 見出しの行（年）が見つかりません")


def _column(header: list[str], names: list[str], where: str) -> int:
    for name in names:
        if name in header:
            return header.index(name)
    raise ValueError(f"{where}: 列が見つかりません: {names}")


def _check_month(row: list[str], as_of: date, where: str) -> None:
    if (int(row[0]), int(row[1])) != (as_of.year, as_of.month):
        raise ValueError(f"{where}: 時点が違う行があります: {row[:2]} （{as_of}）")


# ---- 町丁目別の人口・世帯数 ----


def _parse_population_csv(data: bytes, as_of: date, where: str) -> dict[str, list[dict]]:
    """CSV の町丁目の行を、区ごとに [{"name", 値…}] にする。"""
    header, rows = _csv_header(_csv_rows(data), where)
    ward_col, name_col = _column(header, ["区名"], where), _column(header, ["住所名"], where)
    columns = {key: _column(header, names, where) for key, names in _POPULATION_COLUMNS.items()}
    result: dict[str, list[dict]] = {ward: [] for ward in WARD_CODES}
    for row in rows:
        _check_month(row, as_of, where)
        ward = _ward(row[ward_col], where)
        town = _town_name(row[name_col])
        if not town:
            raise ValueError(f"{where}: 町丁目の名前が空の行があります: {row[:5]}")
        result[ward].append({"name": town} | {key: _number(row[col]) for key, col in columns.items()})
    return result


def _parse_ward_csv(data: bytes, as_of: date, where: str) -> dict[str, dict]:
    """区役所・出張所別の CSV の、所管が「計」の行（区の合計）を区ごとにする。"""
    header, rows = _csv_header(_csv_rows(data), where)
    ward_col, office_col = _column(header, ["区分"], where), _column(header, ["所管"], where)
    columns = {key: _column(header, names, where) for key, names in _WARD_COLUMNS.items()}
    result: dict[str, dict] = {}
    for row in rows:
        _check_month(row, as_of, where)
        if _compact(row[office_col]) != "計" or _compact(row[ward_col]) not in WARD_CODES:
            continue
        ward = _compact(row[ward_col])
        if ward in result:
            raise ValueError(f"{where}: {ward} の合計の行が重複しています")
        result[ward] = {key: _number(row[col]) for key, col in columns.items()}
    missing = set(WARD_CODES) - set(result)
    if missing:
        raise ValueError(f"{where}: 区の合計の行がありません: {sorted(missing)}")
    return result


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す（.xls は xlrd、.xlsx は openpyxl）。"""
    if path.suffix == ".xls":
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


def _blank_row(row: list) -> bool:
    """空の行。空欄と 0 だけの行（2020 年 12 月末の年齢別 Excel の安佐南区の末尾にある）も空とみなす。"""
    return all(cell in ("", None, 0, 0.0) for cell in row)


def _sheet_ward(sheet: str) -> str | None:
    """区のシートの区名。シート名は「中」「西 (総数)」など。区のシートでなければ（「広島市」「目次」）None。"""
    match = re.fullmatch(r"(中|東|南|西|安佐南|安佐北|安芸|佐伯)(?:\(.*\))?", _compact(sheet))
    return match.group(1) + "区" if match else None


def _header_index(rows: list[list], first: str, where: str) -> tuple[int, dict[str, int]]:
    """先頭のセルが first の行（見出し）の番号と、見出しの文字（NFKC・空白なし）から列を引く辞書。"""
    for index, row in enumerate(rows[:8]):
        cells = [_compact(cell) for cell in row]
        if cells and cells[0] == first:
            return index, {cell: j for j, cell in reversed(list(enumerate(cells))) if cell}
    raise ValueError(f"{where}: 見出しの行（{first}）が見つかりません")


def _sheet_month(text: str) -> tuple[int, int] | None:
    """「平成１７年１月３１日現在」「平成２１年１２月末現在」の (年, 月)。"""
    match = re.search(r"(令和|平成)(元|\d+)年(\d{1,2})月(?:末|\d{1,2}日)", unicodedata.normalize("NFKC", text))
    if not match:
        return None
    era, number, month = match.groups()
    return _ERA_START[era] + (1 if number == "元" else int(number)), int(month)


def _check_sheet_date(rows: list[list], as_of: date, where: str) -> None:
    """シートの先頭の数行にある「平成２１年１２月末現在」が、取り込む時点と同じ月であること。"""
    for row in rows[:3]:
        for cell in row:
            found = _sheet_month(str(cell)) if cell not in ("", None) else None
            if found:
                if found != (as_of.year, as_of.month):
                    raise ValueError(f"{where}: 時点が違うシートです: {cell!r} （{as_of}）")
                return
    raise ValueError(f"{where}: シートに時点の記載がありません")


def _parse_population_excel(path: Path, as_of: date, where: str) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    """2009 年までの Excel。区のシート（名前は「中」など）の、区の合計の行（「中　区　計」）と町丁目の行。"""
    towns: dict[str, list[dict]] = {}
    wards: dict[str, dict] = {}
    for sheet, rows in _sheets(path):
        ward = _sheet_ward(sheet)
        if ward is None:
            continue
        here = f"{where} {sheet}"
        _check_sheet_date(rows, as_of, here)
        start, headers = _header_index(rows, "住所名", here)
        columns = {key: headers[name] if name in headers else _missing(here, name) for key, name in _EXCEL_COLUMNS.items()}
        towns[ward] = []
        for row in rows[start + 1 :]:
            if _blank_row(row):
                continue
            name = _compact(row[0])
            if not name:
                raise ValueError(f"{here}: 名前が空の行があります: {row}")
            values = {key: _number(row[col]) for key, col in columns.items()}
            if name == ward + "計":
                if ward in wards:
                    raise ValueError(f"{here}: 区の合計の行が重複しています")
                wards[ward] = values
            else:
                towns[ward].append({"name": name} | values)
    for found in (towns, wards):
        if set(found) != set(WARD_CODES):
            raise ValueError(f"{where}: 区がそろいません: {sorted(found)}")
    return towns, wards


def _missing(where: str, name: str):
    raise ValueError(f"{where}: 列が見つかりません: {name}")


def _population_records(as_of: date, towns: dict[str, list[dict]], wards: dict[str, dict], urls: dict[str, str]) -> list[dict]:
    """区の合計の行の次に、その区の町丁目の行を並べて、標準キーの行を作る。"""
    records = []
    for ward, code in WARD_CODES.items():
        for row_type, row, url in [(ROW_WARD, wards[ward], urls["ward"])] + [(ROW_TOWN, t, urls["town"]) for t in towns[ward]]:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": code,
                    "city_and_county": ward,
                    "row_type": row_type,
                    "street_address": "" if row_type == ROW_WARD else row["name"],
                    "household_total": row["household_total"],
                    "population_total": row["population_total"],
                    "population_male": row["population_male"],
                    "population_female": row["population_female"],
                    "source_url": url,
                }
            )
    return records


# 原典の CSV で区名が誤っている町丁目 -> (原典の区、正しい区)。時点ごとに町丁目の名前を限って直す。
# 2012 年 12 月末の町丁目別 CSV は、佐伯区の 10 町丁目の区名が安芸区になっている（同じ時点の区の合計・Excel・年齢別と、前後の年は佐伯区）。
# 対応表の町丁目が原典の「原典の区」に無ければ止まる（原典が直ったら気づけるように）
WARD_CORRECTIONS = {
    date(2012, 12, 31): {
        "五月が丘二丁目": ("安芸区", "佐伯区"),
        "五月が丘三丁目": ("安芸区", "佐伯区"),
        "五月が丘四丁目": ("安芸区", "佐伯区"),
        "五月が丘五丁目": ("安芸区", "佐伯区"),
        "美鈴が丘東一丁目": ("安芸区", "佐伯区"),
        "美鈴が丘東二丁目": ("安芸区", "佐伯区"),
        "五日市町大字上河内": ("安芸区", "佐伯区"),
        "五日市町大字下河内": ("安芸区", "佐伯区"),
        "五日市町大字上小深川": ("安芸区", "佐伯区"),
        "五日市町大字下小深川": ("安芸区", "佐伯区"),
    }
}


def _correct_wards(towns: dict[str, list[dict]], as_of: date, where: str) -> None:
    """WARD_CORRECTIONS の町丁目を、原典の区から正しい区へ移す（移した先では原典の順で末尾に並べる）。"""
    for name, (wrong, right) in WARD_CORRECTIONS.get(as_of, {}).items():
        found = [t for t in towns[wrong] if t["name"] == name]
        if len(found) != 1:
            raise ValueError(f"{where}: 区名の対応表の町丁目が {wrong} にありません: {name}（原典が直った可能性があります）")
        towns[wrong].remove(found[0])
        towns[right].append(found[0])


def parse_population(as_of: date, files: dict[str, tuple[str, Path]]) -> list[dict]:
    """1 時点の行。files は {"town": (URL, パス)} と、CSV の年は {"ward": (URL, パス)} も。"""
    town_url, town_path = files["town"]
    where = town_url
    if town_path.suffix == ".csv":
        towns = _parse_population_csv(town_path.read_bytes(), as_of, where)
        _correct_wards(towns, as_of, where)
        ward_url, ward_path = files["ward"]
        wards = _parse_ward_csv(ward_path.read_bytes(), as_of, ward_url)
        urls = {"town": town_url, "ward": ward_url}
    else:
        towns, wards = _parse_population_excel(town_path, as_of, where)
        urls = {"town": town_url, "ward": town_url}
    return _population_records(as_of, towns, wards, urls)


# ---- 町丁目別の年齢別人口 ----

_AGE_RE = re.compile(r"^(\d+)歳(以上)?(?::人)?$")


def _age_group(label) -> tuple[str, int, int | None] | None:
    """年齢の見出しを (age_group, age_from, age_to) にする。「0歳」は (0歳, 0, 0)、「100歳以上」は (100歳以上, 100, None)。年齢でなければ None。"""
    match = _AGE_RE.match(_compact(label))
    if not match:
        return None
    age = int(match.group(1))
    if match.group(2):
        return f"{age}歳以上", age, None
    return f"{age}歳", age, age


def _sex(label) -> str:
    """性別の見出し。「総数（男女計）」→ total、「男」「・男」→ male、「女」「・女」→ female。"""
    text = _compact(label).lstrip("・")
    if text == "総数(男女計)":
        return "total"
    if text == "男":
        return "male"
    if text == "女":
        return "female"
    raise ValueError(f"性別として読めません: {label!r}")


def _add_age_row(blocks: dict, ward: str, town: str, sex: str, ages: list[tuple[tuple, str]], where: str) -> None:
    block = blocks.setdefault((ward, town), {})
    if sex in block:
        raise ValueError(f"{where}: {ward}{town} の {sex} の行が重複しています")
    block[sex] = ages


def _parse_age_csv(data: bytes, as_of: date, where: str) -> dict:
    header, rows = _csv_header(_csv_rows(data), where)
    ward_col, name_col = _column(header, ["区名"], where), _column(header, ["住所名"], where)
    sex_col = _column(header, ["性別"], where)
    age_columns = [(j, _age_group(cell)) for j, cell in enumerate(header)]
    age_columns = [(j, group) for j, group in age_columns if group]
    if not age_columns:
        raise ValueError(f"{where}: 年齢の列がありません")
    blocks: dict = {}
    for row in rows:
        _check_month(row, as_of, where)
        _add_age_row(
            blocks,
            _ward(row[ward_col], where),
            _town_name(row[name_col]),
            _sex(row[sex_col]),
            [(group, _number(row[j])) for j, group in age_columns],
            where,
        )
    return blocks


def _parse_age_excel(path: Path, as_of: date, where: str) -> dict:
    """2009 年までの Excel。区のシート（名前は「中」など）に、町丁目ごとに男女計・男・女の 3 行。"""
    blocks: dict = {}
    for sheet, rows in _sheets(path):
        ward = _sheet_ward(sheet)
        if ward is None:
            continue
        here = f"{where} {sheet}"
        _check_sheet_date(rows, as_of, here)
        start, headers = _header_index(rows, "住所名", here)
        sex_col = headers.get("項目名")
        if sex_col is None:
            raise ValueError(f"{here}: 列が見つかりません: 項目名")
        age_columns = [(j, _age_group(name)) for name, j in headers.items()]
        age_columns = sorted((j, group) for j, group in age_columns if group)
        if not age_columns:
            raise ValueError(f"{here}: 年齢の列がありません")
        for row in rows[start + 1 :]:
            if _blank_row(row):
                continue
            town = _town_name(row[0])
            if not town:
                raise ValueError(f"{here}: 名前が空の行があります: {row}")
            _add_age_row(
                blocks,
                ward,
                town,
                _sex(row[sex_col]),
                [(group, _number(row[j])) for j, group in age_columns],
                here,
            )
    return blocks


def _age_records(as_of: date, blocks: dict, url: str) -> list[dict]:
    """町丁目ごとの年齢別人口を、区の順・原典の順に並べて、標準キーの行にする。"""
    if {ward for ward, _ in blocks} != set(WARD_CODES):
        raise ValueError(f"{url}: 区がそろいません: {sorted({ward for ward, _ in blocks})}")
    records = []
    row_order = 0
    for ward, code in WARD_CODES.items():
        for (block_ward, town), sexes in blocks.items():
            if block_ward != ward:
                continue
            if set(sexes) != {"total", "male", "female"}:
                raise ValueError(f"{url}: {ward}{town} の男女計・男・女の行がそろいません: {sorted(sexes)}")
            groups = [group for group, _ in sexes["total"]]
            if any([group for group, _ in sexes[sex]] != groups for sex in ("male", "female")):
                raise ValueError(f"{url}: {ward}{town} の年齢の列が男女で違います")
            row_order += 1
            for index, (group, total) in enumerate(sexes["total"]):
                age_group, age_from, age_to = group
                records.append(
                    {
                        "year": str(as_of.year),
                        "as_of_date": as_of.isoformat(),
                        "row_order": row_order,
                        "city_code": code,
                        "city_and_county": ward,
                        "row_type": ROW_TOWN,
                        "street_address": town,
                        "age_group": age_group,
                        "age_from": str(age_from),
                        "age_to": "" if age_to is None else str(age_to),
                        "population_total": total,
                        "population_male": sexes["male"][index][1],
                        "population_female": sexes["female"][index][1],
                        "source_url": url,
                    }
                )
    return records


def parse_age(as_of: date, files: dict[str, tuple[str, Path]]) -> list[dict]:
    url, path = files["town"]
    blocks = _parse_age_csv(path.read_bytes(), as_of, url) if path.suffix == ".csv" else _parse_age_excel(path, as_of, url)
    return _age_records(as_of, blocks, url)


# ---- 取得 ----


def _cache_path(cache: Path, url: str) -> Path:
    """取得したファイルの置き場。ページごとのフォルダ名を付けて重なりを避ける。"""
    parts = url.split("?")[0].split("/")
    return cache / f"{parts[-2]}_{parts[-1]}"


class _Fetcher:
    """ファイルを取得してキャッシュに置く。直近の時点は毎回取得し直す。同じ実行の中では、同じファイルを2度取得しない。"""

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


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


# CSV に誤りがあり、Excel を読む時点 -> 理由。2020 年 12 月末の年齢別人口の CSV は、西区の町丁目の名前が 1 行ずれている
# （南観音五丁目の行に南観音六丁目の値が入るなど、56 町丁目。同じ時点の Excel と人口の表は合っている）
EXCEL_INSTEAD_OF_CSV = {("age", date(2020, 12, 31))}


def _pick(urls: dict[str, str], as_of: date, page: str, kind: str) -> str:
    """CSV があれば CSV、無ければ Excel。2010 年からの時点は CSV か、EXCEL_INSTEAD_OF_CSV の Excel を読む。"""
    if (kind, as_of) in EXCEL_INSTEAD_OF_CSV:
        return urls["excel"]
    if "csv" in urls:
        return urls["csv"]
    if as_of.year >= 2010:
        raise RuntimeError(f"{page}: {as_of} の CSV がありません")
    return urls["excel"]


def _run(kind: str, points: dict[date, dict[str, dict[str, str]]], page: str, parse, fetcher: _Fetcher, fetched_at: str):
    """時点ごとにファイルを取得して parse し、(行, source.ndjson の行) を返す。points は 時点 -> {"town": {...}, "ward": {...}}。"""

    def one(as_of: date):
        files, statuses = {}, []
        for role, urls in points[as_of].items():
            url = _pick(urls, as_of, page, kind)
            path, status = fetcher.get(url, as_of)
            files[role] = (url, path)
            statuses.append((url, status))
        parsed = parse(as_of, files)
        if not parsed:
            raise RuntimeError(f"{page}: {as_of} の行がありません")
        return as_of, statuses, parsed

    rows, entries = [], []
    with ThreadPoolExecutor(WORKERS) as pool:
        for as_of, statuses, parsed in pool.map(one, sorted(points)):
            rows.extend(parsed)
            for url, status in statuses:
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


def population_points() -> dict[date, dict[str, dict[str, str]]]:
    """町丁目別の人口・世帯数の 集計時点 -> ファイルの URL（2005 年 1 月末から最新まで）。
    2010 年 1 月末からは、区の合計に使う区役所・出張所別の CSV も付ける。"""
    town, ward = _files(POPULATION_PAGE), _files(WARD_PAGE)
    selected = _select_points(town)
    points = {}
    for as_of in selected:
        points[as_of] = {"town": town[as_of]}
        if as_of.year >= 2010:
            if as_of not in ward:
                raise RuntimeError(f"{WARD_PAGE}: {as_of} のファイルがありません")
            points[as_of]["ward"] = ward[as_of]
    return points


def age_points() -> dict[date, dict[str, dict[str, str]]]:
    """年齢別人口の 集計時点 -> ファイルの URL（2003 年 3 月末から最新まで）。"""
    town = _files(AGE_PAGE)
    return {as_of: {"town": town[as_of]} for as_of in _select_points(town)}


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    population, age = population_points(), age_points()
    if not population or not age:
        raise RuntimeError(f"時点のページが見つかりません: {POPULATION_PAGE} {AGE_PAGE}")
    latest = max(population)
    fetcher = _Fetcher(cache, date(latest.year - REFRESH_YEARS + 1, 1, 1))
    fetched_at = datetime.now(UTC).isoformat()
    logger.info(f"  population points: {len(population)} ({min(population)} - {latest})")
    logger.info(f"  age points: {len(age)} ({min(age)} - {max(age)})")

    rows, entries = _run("population", population, POPULATION_PAGE, parse_population, fetcher, fetched_at)
    _write(dest / _OUTPUT_FILENAME, rows)
    age_rows, age_entries = _run("age", age, AGE_PAGE, parse_age, fetcher, fetched_at)
    _write(dest / _AGE_OUTPUT_FILENAME, age_rows)
    _write(dest / _SOURCE_FILENAME, entries + age_entries)

    logger.info(f"  town_population: {len(rows)} rows / {len(population)} points")
    logger.info(f"  town_population_by_age: {len(age_rows)} rows / {len(age)} points")
