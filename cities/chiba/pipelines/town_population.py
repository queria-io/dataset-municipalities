"""千葉市「町丁別人口及び世帯数」「町丁別年齢別人口」のダウンロード。

千葉市の統計ページ「年齢別・町丁別・小学校区別人口」（クリエイティブ・コモンズ表示 4.0 国際ライセンス）から、
住民基本台帳による町丁別の人口を取り込む。

- 「町丁別人口及び世帯数」: 平成 4 年から。2010 年までは 3 月末と 9 月末だけ、2011 年からは毎月末。
  年ごとの Excel（月ごとのシート）が、2023 年までは「過去の町丁別人口及び世帯数」に、最新の年は
  「年齢別・町丁別・小学校区別人口」にある。シートの並びは 2 通りで、2017 年 12 月末からは区名・住所・
  世帯数・日本人と外国人の男女別の列、それより前は町丁名・人口総数・男・女・世帯数の列。
- 「町丁別年齢別人口」: 平成 5 年から。区ごとの Excel で、町丁ごとに総数・男・女の 3 行、列は 1 歳ごと（100 歳以上まで）。
  2023 年までは 3・6・9・12 月末ごとのファイル（年ごとのシート）、2024 年からは区・年ごとのファイル（月末ごとのシート）。
  区の合計も 1 つ目の町丁として並ぶ（町丁名が「総数」）。男性か女性が 3 人以下の町丁は、年齢別の人口が空欄になる。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧は、ファイルのシートの名前から作る。取り込む時点のシートは、中の日付が時点と同じことを確かめる。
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

SITE = "https://www.city.chiba.jp/"
_TOKEI = SITE + "sogoseisaku/sogoseisaku/kikaku/tokei/"

CURRENT_PAGE = _TOKEI + "jinkou-jyuki.html"
POPULATION_PAST_PAGE = _TOKEI + "tyo-setai-jyuki_past.html"
AGE_PAST_PAGE = _TOKEI + "tyo-age-jyuki_past.html"

# 取り込むのは商用利用と再配布が許諾された CC BY のファイルだけ。ファイルのリンクに、この表示の画像（alt）が無ければ止める（NFKC で比べる）
LICENSE_MARK = "クリエイティブ・コモンズ表示4.0国際ライセンス"

# 毎回取得し直す、ファイル名の年（直近の年から数える）の数
REFRESH_YEARS = 2

# 同時に取得する数と、同一ホストへの連続リクエストの間隔（秒）
WORKERS = 4
REQUEST_INTERVAL = 0.3

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "中央区": "12101",
    "花見川区": "12102",
    "稲毛区": "12103",
    "若葉区": "12104",
    "緑区": "12105",
    "美浜区": "12106",
}

ROW_WARD, ROW_TOWN = "区", "町丁"
AGE_TOTAL = "総数"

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

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"

# 町丁別人口及び世帯数のファイル（cho_zin…）と、町丁別年齢別人口のファイル（区ごと）の名前
_POPULATION_FILE = re.compile(r"/cho_zin[^/]*\.xlsx?$")
_AGE_YEAR_FILE = re.compile(r"/\d\d_(?:tyu|han|ina|wak|mid|mih)_tyo(\d{4})\.xls$")
_AGE_QUARTER_FILE = re.compile(r"/(?:tyu|han|ina|wak|mid|mih)_tyo(03|06|09|12)\.xls$")

# 町丁別人口及び世帯数で、区の下の行にある、区全体の内訳の行（町丁ではない）。区の行の直後にだけ並ぶ
_WARD_BREAKDOWN = {"住民基本台帳", "外国人登録", "日本人人口", "外国人人口", "混合世帯人口", "混合世帯"}

# 原典で同じ町丁が 2 行ある点 -> 区・町丁。区の合計と合う 1 行目を取り、2 行目は読まない（ちょうど 2 行でなければ止まる）。
# 町丁別人口及び世帯数: 2012 年 12 月末の若葉区の若松台3丁目（1 行目 1,897 人、2 行目 1,907 人。区の合計は 1 行目だけの和）。
# 町丁別年齢別人口: 1993・1994 年 3 月末の稲毛区の弥生町と六方町（2 行目は両年とも同じ値で、区の合計は 1 行目だけの和）と、
# 2012 年 12 月末の若葉区の若松台3丁目（1 行目は人口の表の 1 行目と同じ）
POPULATION_DUPLICATES = {
    date(2012, 12, 31): [("若葉区", "若松台3丁目")],
}
AGE_DUPLICATES = {
    date(1993, 3, 31): [("稲毛区", "弥生町"), ("稲毛区", "六方町")],
    date(1994, 3, 31): [("稲毛区", "弥生町"), ("稲毛区", "六方町")],
    date(2012, 12, 31): [("若葉区", "若松台3丁目")],
}


def _truncated_names() -> dict[date, dict[tuple[str, str], str]]:
    """町丁別年齢別人口で、町丁名の「丁目」が「丁」で切れている町丁 -> 正しい名前（点ごと）。
    緑区のおゆみ野中央 1〜9 丁目（2002〜2011 年 3 月末、2012〜2016 年 12 月末）と、あすみが丘東 1〜5 丁目
    （2011 年 3 月末、2012〜2016 年 12 月末）。同じ時点の人口の表は「丁目」。"""
    later = [date(year, 12, 31) for year in range(2012, 2017)]
    groups = [
        ("おゆみ野中央", range(1, 10), [date(year, 3, 31) for year in range(2002, 2012)] + later),
        ("あすみが丘東", range(1, 6), [date(2011, 3, 31)] + later),
    ]
    table: dict[date, dict[tuple[str, str], str]] = {}
    for stem, numbers, points in groups:
        for as_of in points:
            for number in numbers:
                table.setdefault(as_of, {})[("緑区", f"{stem}{number}丁")] = f"{stem}{number}丁目"
    return table


AGE_NAME_CORRECTIONS = _truncated_names()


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


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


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


def _int(value) -> int | None:
    text = _number(value)
    return int(text) if text else None


def _town_name(value) -> str:
    """町丁の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。外字や制御文字があれば止める。"""
    name = _compact(value)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(f"町丁の名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
    return name


def _ward(value, where: str) -> str:
    ward = _compact(value)
    if ward not in WARD_CODES:
        raise ValueError(f"{where}: 区として読めません: {value!r}")
    return ward


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, number: str) -> int:
    return _ERA_START[era] + (1 if number == "元" else int(number))


# ---- Excel ----


class _Book:
    """Excel（.xls は xlrd、.xlsx は openpyxl）。シート名の一覧と、シートの行を読む。"""

    def __init__(self, path: Path):
        self.path = path
        if path.suffix == ".xls":
            import xlrd

            self._book = xlrd.open_workbook(path, on_demand=True)
            self.names = list(self._book.sheet_names())
            self.datemode = self._book.datemode
        else:
            import openpyxl

            self._book = openpyxl.load_workbook(path, read_only=True, data_only=True)
            self.names = list(self._book.sheetnames)
            self.datemode = 0

    def rows(self, name: str) -> list[list]:
        if self.path.suffix == ".xls":
            sheet = self._book.sheet_by_name(name)
            rows = [sheet.row_values(i) for i in range(sheet.nrows)]
            self._book.unload_sheet(name)
            return rows
        return [list(row) for row in self._book[name].iter_rows(values_only=True)]

    def close(self) -> None:
        if self.path.suffix == ".xls":
            self._book.release_resources()
        else:
            self._book.close()


# ---- ページをたどって時点とファイルの URL を集める ----


def _listing(page_url: str) -> list[tuple[str, str]]:
    """ページの「オープンデータ」のファイルのリンク (URL, 文言) を返す。リンクに CC BY の表示が無ければ止める。
    本文のリンクにあって、表示のあるリンクに無いファイルがあっても止める。"""
    html = _text(page_url)
    licensed = []
    for alt, href, label in re.findall(
        r'<p class="opdata_license"><img[^>]*alt="([^"]*)"[^>]*>\s*<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S
    ):
        url = urljoin(page_url, href.replace("&amp;", "&"))
        if LICENSE_MARK not in unicodedata.normalize("NFKC", alt):
            raise RuntimeError(f"{url}: {LICENSE_MARK} の表示がありません")
        licensed.append((url, re.sub(r"<[^>]+>", "", label).strip()))
    found = {url for url, _ in licensed}
    for href in re.findall(r'<a [^>]*href="([^"]+\.xlsx?)"', html):
        url = urljoin(page_url, href)
        if url not in found and (_POPULATION_FILE.search(url) or _AGE_YEAR_FILE.search(url) or _AGE_QUARTER_FILE.search(url)):
            raise RuntimeError(f"{page_url}: ライセンスの表示が無いファイルがあります: {url}")
    return licensed


def population_urls() -> list[str]:
    urls = []
    for page in (CURRENT_PAGE, POPULATION_PAST_PAGE):
        urls += [url for url, _ in _listing(page) if _POPULATION_FILE.search(url)]
    return sorted(set(urls))


def age_urls() -> list[str]:
    urls = []
    for page in (CURRENT_PAGE, AGE_PAST_PAGE):
        urls += [url for url, _ in _listing(page) if _AGE_YEAR_FILE.search(url) or _AGE_QUARTER_FILE.search(url)]
    return sorted(set(urls))


def _population_sheet_date(name: str) -> date | None:
    """町丁別人口及び世帯数のシート名（「令和7年12月」「平成23年1月」「H22.9」）の月末日。"""
    text = _compact(name)
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月", text)
    if match:
        return _month_end(_era_year(match.group(1), match.group(2)), int(match.group(3)))
    match = re.fullmatch(r"H(\d+)\.(\d{1,2})", text)
    if match:
        return _month_end(1988 + int(match.group(1)), int(match.group(2)))
    return None


def _age_sheet_date(name: str, url: str) -> date | None:
    """町丁別年齢別人口のシート名の月末日。区・年のファイルは「令和7年12月末」、3・6・9・12 月末のファイルは「令和5年」（月はファイル名）。"""
    text = _compact(name)
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月末", text)
    if match and _AGE_YEAR_FILE.search(url):
        return _month_end(_era_year(match.group(1), match.group(2)), int(match.group(3)))
    match = re.fullmatch(r"(令和|平成)(元|\d+)年", text)
    quarter = _AGE_QUARTER_FILE.search(url)
    if match and quarter:
        return _month_end(_era_year(match.group(1), match.group(2)), int(quarter.group(1)))
    return None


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


# ---- 町丁別人口及び世帯数 ----


def _population_date(rows: list[list], layout: str, datemode: int) -> date:
    """シートの先頭にある日付。区名の列の並び（B）は 2 行目の日付、町丁名の列の並び（A）は 4 行目の「平成２２年９月末日現在」。"""
    if layout == "B":
        value = rows[1][0]
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, float):
            import xlrd

            return xlrd.xldate.xldate_as_datetime(value, datemode).date()
        raise ValueError(f"日付として読めません: {value!r}")
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月末日?現在", _compact(rows[3][0]))
    if not match:
        raise ValueError(f"日付として読めません: {rows[3][0]!r}")
    return _month_end(_era_year(match.group(1), match.group(2)), int(match.group(3)))


def _header(rows: list[list], where: str) -> tuple[str, int, dict[str, int]]:
    """見出しの行と列の位置。見出しの文字で列を決め、無ければ止める。
    B: 区名・住所・世帯数・日本人－男…・総合計：人口（2017 年 12 月末から）。A: 町丁名・人口総数・人口（男）・人口（女）・世帯数。"""
    for index, row in enumerate(rows[:15]):
        cells = {_compact(cell): j for j, cell in enumerate(row) if _compact(cell)}
        if "住所" in cells and "世帯数" in cells:
            need = {"ward": "区名", "name": "住所", "household_total": "世帯数", "jm": "日本人-男", "jf": "日本人-女", "fm": "外国人-男", "ff": "外国人-女"}
            columns = {key: cells[label] for key, label in need.items() if label in cells}
            total = [cells[label] for label in ("総合計:人口", "合計人数") if label in cells]
            if len(columns) != len(need) or len(total) != 1:
                raise ValueError(f"{where}: 列の見出しがそろいません: {sorted(cells)}")
            columns["total"] = total[0]
            return "B", index, columns
        if "町丁名" in cells and "人口総数" in cells:
            need = {"name": "町丁名", "population_total": "人口総数", "population_male": "人口(男)", "population_female": "人口(女)", "household_total": "世帯数"}
            if any(label not in cells for label in need.values()):
                raise ValueError(f"{where}: 列の見出しがそろいません: {sorted(cells)}")
            return "A", index, {key: cells[label] for key, label in need.items()}
    raise ValueError(f"{where}: 見出しの行がありません")


def _record(household, total, male, female) -> dict[str, str]:
    return {"household_total": household, "population_total": total, "population_male": male, "population_female": female}


def _parse_population_sheet(rows: list[list], layout: str, header: int, columns: dict[str, int], where: str) -> dict[str, dict]:
    """区 -> {"total": 区の合計の行, "towns": [{"name", …}]}。ブロックの先頭が読めないまま行に当たったら止める。"""
    wards: dict[str, dict] = {}
    current = None
    for index in range(header + 1, len(rows)):
        row = rows[index]
        here = f"{where} {index + 1}行目"
        if all(_compact(cell) == "" for cell in row):
            continue
        if layout == "A":
            label = _compact(row[columns["name"]])
            if label == "町丁名":
                continue
            if label == "行政区":
                break
            if label == "":
                raise ValueError(f"{here}: 名前の無い行があります: {row[:5]!r}")
            values = _record(*(_number(row[columns[key]]) for key in ("household_total", "population_total", "population_male", "population_female")))
            ward_name = label[: -len("合計")] if label.endswith("合計") else label
            if ward_name in WARD_CODES:
                if ward_name in wards:
                    raise ValueError(f"{here}: 区の合計の行が重複しています: {label}")
                current = ward_name
                wards[current] = {"total": values, "towns": [], "breakdown_open": True}
                continue
            if current is None:
                raise ValueError(f"{here}: 区の合計の行の前に行があります: {label!r}")
            if all(v == "" for v in values.values()):
                raise ValueError(f"{here}: 値の無い行があります: {label!r}")
            if label in _WARD_BREAKDOWN:
                if not wards[current]["breakdown_open"]:
                    raise ValueError(f"{here}: 町丁の間に区の内訳の行があります: {label}")
                continue
            wards[current]["breakdown_open"] = False
            wards[current]["towns"].append({"name": _town_name(row[columns["name"]]), **values})
        else:
            ward_cell, name = _compact(row[columns["ward"]]), _compact(row[columns["name"]])
            if ward_cell == "総合計":
                continue
            numbers = {key: _int(row[columns[key]]) for key in ("household_total", "jm", "jf", "fm", "ff", "total")}
            if any(v is None for v in numbers.values()):
                raise ValueError(f"{here}: 空欄の数値があります: {ward_cell}{name}")
            values = _record(
                str(numbers["household_total"]),
                str(numbers["total"]),
                str(numbers["jm"] + numbers["fm"]),
                str(numbers["jf"] + numbers["ff"]),
            )
            if ward_cell.endswith("合計"):
                ward_name = _ward(ward_cell[: -len("合計")], here)
                if ward_name != current or "total" in wards[current]:
                    raise ValueError(f"{here}: 区の合計の行の位置が違います: {ward_cell}")
                wards[current]["total"] = values
                continue
            if ward_cell:
                current = _ward(ward_cell, here)
                if current in wards:
                    raise ValueError(f"{here}: 区のブロックが重複しています: {ward_cell}")
                wards[current] = {"towns": [], "breakdown_open": False}
            if current is None or not name:
                raise ValueError(f"{here}: 区や町丁の名前が読めない行があります: {row[:3]!r}")
            wards[current]["towns"].append({"name": _town_name(row[columns["name"]]), **values})
    if set(wards) != set(WARD_CODES):
        raise ValueError(f"{where}: 区がそろいません: {sorted(wards)}")
    for ward, block in wards.items():
        if "total" not in block:
            raise ValueError(f"{where}: {ward} の合計の行がありません")
    return wards


def _remove_duplicates(wards: dict[str, dict], table: dict[date, list[tuple[str, str]]], as_of: date, where: str) -> None:
    """表の町丁を 1 行目だけにする。表に無い重複があれば止まる。表の町丁がちょうど 2 行でなければ止まる（原典が直ったら気づける）。"""
    listed = set(table.get(as_of, []))
    for ward, block in wards.items():
        names = [town["name"] for town in block["towns"]]
        for name in sorted(set(names)):
            count = names.count(name)
            if (ward, name) in listed:
                if count != 2:
                    raise ValueError(f"{where}: {ward}{name} が {count} 行です（2 行のはず。原典が直った可能性があります）")
                seen = False
                kept = []
                for town in block["towns"]:
                    if town["name"] == name:
                        if seen:
                            continue
                        seen = True
                    kept.append(town)
                block["towns"] = kept
            elif count > 1:
                raise ValueError(f"{where}: {ward}{name} が {count} 行あります")
    for ward, name in listed:
        if name not in [town["name"] for town in wards[ward]["towns"]]:
            raise ValueError(f"{where}: {ward}{name} が原典にありません")


def parse_population(as_of: date, url: str, book: _Book, sheet: str) -> list[dict]:
    where = f"{url} {sheet}"
    rows = book.rows(sheet)
    if not rows:
        raise ValueError(f"{where}: シートが空です")
    layout, header, columns = _header(rows, where)
    found = _population_date(rows, layout, book.datemode)
    if found != as_of:
        raise ValueError(f"{where}: シートの日付 {found} が時点 {as_of} と違います")
    wards = _parse_population_sheet(rows, layout, header, columns, where)
    _remove_duplicates(wards, POPULATION_DUPLICATES, as_of, where)
    records: list[dict] = []
    for ward, code in WARD_CODES.items():
        block = wards[ward]
        for row_type, row in [(ROW_WARD, {"name": "", **block["total"]})] + [(ROW_TOWN, town) for town in block["towns"]]:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": code,
                    "city_and_county": ward,
                    "row_type": row_type,
                    "street_address": row["name"],
                    "household_total": row["household_total"],
                    "population_total": row["population_total"],
                    "population_male": row["population_male"],
                    "population_female": row["population_female"],
                    "source_url": url,
                }
            )
    return records


# ---- 町丁別年齢別人口 ----

_SEXES = {"総数": "total", "男": "male", "女": "female"}
# 年齢の行: (age_group, age_from, age_to)。0〜99 歳は 1 歳ごと、100 歳以上は上限なし
_AGE_LAYOUT = [(f"{age}歳", age, age) for age in range(100)] + [("100歳以上", 100, None)]


def _age_date(rows: list[list]) -> date:
    """シートの先頭（B1）の「令和７年１２月３１日現在」。「平成１４年３月３１現在」のように日が付かないものもある。"""
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日?現在", _compact(rows[0][1]))
    if not match:
        raise ValueError(f"日付として読めません: {rows[0][1]!r}")
    as_of = date(_era_year(match.group(1), match.group(2)), int(match.group(3)), int(match.group(4)))
    if as_of != _month_end(as_of.year, as_of.month):
        raise ValueError(f"月末の日付ではありません: {rows[0][1]!r}")
    return as_of


def _age_columns(rows: list[list], where: str) -> tuple[int, dict[str, int], list[tuple[int, str, int, int | None]]]:
    """見出しの行（「ＡＬＬ」の列がある行）と、総数の列と、年齢の列 (列, age_group, age_from, age_to)。
    0〜99 歳が 1 歳ごと、「100以上」が 100 歳以上。0-14・15-64・65- の列は 1 歳ごとの和なので読まない。"""
    for index, row in enumerate(rows[:6]):
        labels = [_compact(cell) for cell in row]
        if "ALL" not in [label.upper() for label in labels]:
            continue
        total = [j for j, label in enumerate(labels) if label.upper() == "ALL"]
        ages = []
        for j, cell in enumerate(row):
            if isinstance(cell, (int, float)) and not isinstance(cell, bool) and cell == int(cell):
                age = int(cell)
                ages.append((j, f"{age}歳", age, age))
            elif _compact(cell) == "100以上":
                ages.append((j, "100歳以上", 100, None))
        if len(total) != 1 or [age for _, _, age, _ in ages] != list(range(101)):
            raise ValueError(f"{where}: 総数や年齢の列がそろいません")
        return index, {"total": total[0]}, ages
    raise ValueError(f"{where}: 見出しの行がありません")


def _parse_age_sheet(rows: list[list], where: str) -> list[dict]:
    """ブロック（町丁ごとの総数・男・女の 3 行）のリスト。区の合計のブロックは町丁名が「総数」。"""
    header, columns, ages = _age_columns(rows, where)
    blocks: list[dict] = []
    current = None
    for index in range(header + 1, len(rows)):
        row = rows[index]
        here = f"{where} {index + 1}行目"
        if all(_compact(cell) == "" for cell in row):
            continue
        label, ward_cell, name = _compact(row[3]), _compact(row[1]), _compact(row[2])
        if current is None and name == "町丁名" and label == "" and ward_cell == "":
            continue
        if label == AGE_TOTAL:
            if not ward_cell or not name:
                raise ValueError(f"{here}: 区や町丁の名前が読めません: {row[:4]!r}")
            current = {"ward": _ward(ward_cell, here), "town": name if name == AGE_TOTAL else _town_name(row[2]), "sexes": {}}
            blocks.append(current)
        if current is None or label not in _SEXES:
            raise ValueError(f"{here}: 総数の行より前、または読めない行があります: {row[:4]!r}")
        if label != AGE_TOTAL and (ward_cell or name):
            raise ValueError(f"{here}: 男女の行に区や町丁の名前があります: {row[:4]!r}")
        sex = _SEXES[label]
        if sex in current["sexes"]:
            raise ValueError(f"{here}: {current['ward']}{current['town']} の {label} の行が重複しています")
        values = [_number(row[j]) for j, _, _, _ in ages]
        if any(v == "" for v in values) and not all(v == "" for v in values):
            raise ValueError(f"{here}: 年齢の一部だけが空欄です: {current['ward']}{current['town']}")
        total = _number(row[columns["total"]])
        if total == "":
            raise ValueError(f"{here}: 総数が空欄です: {current['ward']}{current['town']}")
        current["sexes"][sex] = {"total": total, "ages": values}
    for block in blocks:
        if set(block["sexes"]) != set(_SEXES.values()):
            raise ValueError(f"{where}: {block['ward']}{block['town']} の総数・男・女の行がそろいません")
    return blocks


def _apply_name_corrections(blocks: list[dict], as_of: date, where: str) -> None:
    """AGE_NAME_CORRECTIONS の町丁名を直す。表の町丁名が原典に無ければ止まる。直した名前がすでに原典にあっても止まる。"""
    names = {(block["ward"], block["town"]) for block in blocks}
    table = {key: right for key, right in AGE_NAME_CORRECTIONS.get(as_of, {}).items() if key[0] in {ward for ward, _ in names}}
    for (ward, wrong), right in table.items():
        if (ward, wrong) not in names:
            raise ValueError(f"{where}: 名前の対応表の町丁が {ward} にありません: {wrong}（原典が直った可能性があります）")
        if (ward, right) in names:
            raise ValueError(f"{where}: {ward}{right} が原典にすでにあります")
    for block in blocks:
        block["town"] = table.get((block["ward"], block["town"]), block["town"])


def _remove_age_duplicates(blocks: list[dict], as_of: date, where: str) -> list[dict]:
    keys = [(block["ward"], block["town"]) for block in blocks]
    listed = {key for key in AGE_DUPLICATES.get(as_of, []) if key[0] in {ward for ward, _ in keys}}
    kept, seen = [], set()
    for block, key in zip(blocks, keys):
        count = keys.count(key)
        if key in listed:
            if count != 2:
                raise ValueError(f"{where}: {key[0]}{key[1]} が {count} 行です（2 行のはず。原典が直った可能性があります）")
            if key in seen:
                continue
            seen.add(key)
        elif count > 1:
            raise ValueError(f"{where}: {key[0]}{key[1]} が {count} 行あります")
        kept.append(block)
    for key in listed:
        if key not in seen:
            raise ValueError(f"{where}: {key[0]}{key[1]} が原典にありません")
    return kept


def parse_age(as_of: date, sheets: list[tuple[str, _Book, str]]) -> list[dict]:
    """1 時点の行。sheets は 区ごとのファイルの (URL, ブック, シート名)。"""
    by_ward: dict[str, tuple[str, list[dict]]] = {}
    for url, book, sheet in sheets:
        where = f"{url} {sheet}"
        rows = book.rows(sheet)
        if not rows:
            raise ValueError(f"{where}: シートが空です")
        found = _age_date(rows)
        if found != as_of:
            raise ValueError(f"{where}: シートの日付 {found} が時点 {as_of} と違います")
        blocks = _parse_age_sheet(rows, where)
        _apply_name_corrections(blocks, as_of, where)
        blocks = _remove_age_duplicates(blocks, as_of, where)
        wards = {block["ward"] for block in blocks}
        if len(wards) != 1 or wards & set(by_ward):
            raise ValueError(f"{where}: 区が 1 つではないか、他のファイルと重なります: {sorted(wards)}")
        by_ward[wards.pop()] = (url, blocks)
    if set(by_ward) != set(WARD_CODES):
        raise ValueError(f"{as_of}: 区がそろいません: {sorted(by_ward)}")
    records: list[dict] = []
    row_order = 0
    for ward, code in WARD_CODES.items():
        url, blocks = by_ward[ward]
        totals = [block for block in blocks if block["town"] == AGE_TOTAL]
        if len(totals) != 1 or blocks[0] is not totals[0]:
            raise ValueError(f"{url}: {ward} の合計のブロックが先頭に 1 つありません")
        for block in blocks:
            row_order += 1
            row_type = ROW_WARD if block["town"] == AGE_TOTAL else ROW_TOWN
            sexes = block["sexes"]
            base = {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": row_order,
                "city_code": code,
                "city_and_county": ward,
                "row_type": row_type,
                "street_address": "" if row_type == ROW_WARD else block["town"],
                "source_url": url,
            }
            entries = [(AGE_TOTAL, "", "", sexes["total"]["total"], sexes["male"]["total"], sexes["female"]["total"])]
            for k, (group, age_from, age_to) in enumerate(_AGE_LAYOUT):
                entries.append(
                    (
                        group,
                        str(age_from),
                        "" if age_to is None else str(age_to),
                        sexes["total"]["ages"][k],
                        sexes["male"]["ages"][k],
                        sexes["female"]["ages"][k],
                    )
                )
            for group, age_from, age_to, total, male, female in entries:
                records.append(
                    base
                    | {
                        "age_group": group,
                        "age_from": age_from,
                        "age_to": age_to,
                        "population_total": total,
                        "population_male": male,
                        "population_female": female,
                    }
                )
    return records


# ---- 取得 ----


def _cache_path(cache: Path, url: str) -> Path:
    return cache / url.split("?")[0].rsplit("/", 1)[-1]


def _check_file(path: Path, url: str) -> None:
    """Excel のファイルであること（xls は OLE、xlsx は zip）。エラーページの HTML を取り込まないため。"""
    head = path.read_bytes()[:4]
    if head not in (b"\xd0\xcf\x11\xe0", b"PK\x03\x04"):
        raise RuntimeError(f"{url}: Excel のファイルではありません")


class _Fetcher:
    """ファイルを取得してキャッシュに置く。ファイル名の年が直近の REFRESH_YEARS 年以内のものは毎回取得し直す。"""

    def __init__(self, cache: Path, refresh_from_year: int):
        self.cache = cache
        self.refresh_from_year = refresh_from_year
        self.done: set[str] = set()
        self.lock = threading.Lock()

    def get(self, url: str) -> tuple[Path, str]:
        path = _cache_path(self.cache, url)
        years = [int(year) for year in re.findall(r"(20\d\d)", path.name)]
        with self.lock:
            fresh = url in self.done
            self.done.add(url)
        if fresh or (path.exists() and not (years and max(years) >= self.refresh_from_year)):
            return path, "cached"
        temporary = path.with_suffix(path.suffix + ".part")
        temporary.write_bytes(_get(url))
        _check_file(temporary, url)
        temporary.replace(path)
        return path, "downloaded"


def _write(f, rows: list[dict]) -> None:
    for row in rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _fetch_all(urls: list[str], fetcher: _Fetcher) -> dict[str, tuple[Path, str]]:
    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(zip(urls, pool.map(fetcher.get, urls)))


def _sheet_points(urls: list[str], files: dict[str, tuple[Path, str]], sheet_date) -> tuple[dict[date, list[tuple[str, str]]], dict[str, _Book]]:
    """時点 -> [(URL, シート名)]。シート名は時点にできなければ止める。"""
    points: dict[date, list[tuple[str, str]]] = {}
    books = {}
    for url in urls:
        book = books[url] = _Book(files[url][0])
        for name in book.names:
            as_of = sheet_date(name, url)
            if as_of is None:
                raise ValueError(f"{url}: シート名が時点として読めません: {name!r}")
            points.setdefault(as_of, []).append((url, name))
    return points, books


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    population_list, age_list = population_urls(), age_urls()
    if not population_list or not age_list:
        raise RuntimeError(f"ファイルが見つかりません: {CURRENT_PAGE} {POPULATION_PAST_PAGE} {AGE_PAST_PAGE}")
    newest = max(int(year) for url in population_list + age_list for year in re.findall(r"(20\d\d)", url.rsplit("/", 1)[-1]))
    fetcher = _Fetcher(cache, newest - REFRESH_YEARS + 1)
    files = _fetch_all(population_list + age_list, fetcher)
    fetched_at = datetime.now(UTC).isoformat()

    population_points, population_books = _sheet_points(population_list, files, lambda name, url: _population_sheet_date(name))
    age_points, age_books = _sheet_points(age_list, files, _age_sheet_date)
    for points in (population_points, age_points):
        for as_of, entries in points.items():
            if points is population_points and len(entries) != 1:
                raise ValueError(f"{as_of}: 町丁別人口及び世帯数のシートが重複しています: {entries}")
    population_selected, age_selected = _select_points(population_points), _select_points(age_points)
    logger.info(f"  population points: {len(population_selected)} ({population_selected[0]} - {population_selected[-1]})")
    logger.info(f"  age points: {len(age_selected)} ({age_selected[0]} - {age_selected[-1]})")

    entries = []
    row_count = age_row_count = 0
    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out, (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as age_out:
        for as_of in population_selected:
            ((url, sheet),) = population_points[as_of]
            parsed = parse_population(as_of, url, population_books[url], sheet)
            _write(out, parsed)
            row_count += len(parsed)
            entries.append(_source_entry("population", as_of, POPULATION_PAST_PAGE, url, files, fetched_at, len(parsed)))
            logger.info(f"  population {as_of}: {len(parsed)} rows")
        for as_of in age_selected:
            sheets = [(url, age_books[url], sheet) for url, sheet in age_points[as_of]]
            parsed = parse_age(as_of, sheets)
            _write(age_out, parsed)
            age_row_count += len(parsed)
            for url, _, _ in sheets:
                entries.append(_source_entry("age", as_of, AGE_PAST_PAGE, url, files, fetched_at, len(parsed)))
            logger.info(f"  age {as_of}: {len(parsed)} rows")
    for book in list(population_books.values()) + list(age_books.values()):
        book.close()
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(f"  town_population: {row_count} rows / {len(population_selected)} points")
    logger.info(f"  town_population_by_age: {age_row_count} rows / {len(age_selected)} points")


def _source_entry(kind: str, as_of: date, page: str, url: str, files: dict, fetched_at: str, row_count: int) -> dict:
    return {
        "kind": kind,
        "as_of_date": as_of.isoformat(),
        "page": page,
        "url": url,
        "fetched_at": fetched_at,
        "status": files[url][1],
        "row_count": row_count,
    }
