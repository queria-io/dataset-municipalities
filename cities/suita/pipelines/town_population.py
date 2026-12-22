"""吹田市「毎月末町丁別人口・世帯数」「町丁別・年齢別人口（5歳刻み）、世帯数」のダウンロード。

吹田市の統計ページ（クリエイティブ・コモンズ 表示 4.0 国際ライセンス）から、町丁別の世帯数・人口と、町丁別の年齢（5 歳階級）別人口を取り込む。

- 「毎月末町丁別人口・世帯数」: 1 年分（2019 年は 1〜4 月と 5〜12 月の 2 つ）が 1 つの Excel で、月ごとに 1 シート。2013 年 1 月末から。
  シートは、題名・日付・見出し（漢字町名・総数・男・女・世帯数。列の順は年で違う）・町丁の行・「総計」の行・秘匿の説明の順。
  町丁の行は丁目の番号を名前に含み、町の合計の行は無い。人口が 0 の町丁の行もある。
- 「町丁別・年齢別人口（5歳刻み）、世帯数」: 3 月末と 9 月末ごとに 1 つの Excel（シートは 1 つ）。2011 年 9 月末から Excel がある（それ以前は PDF）。
  先頭の「市内全域」の行の次に町丁の行が並び、列は世帯数・人口総数・年少人口・0〜4 歳〜85〜89 歳・90 歳以上など。男女別はない。
  見出しの位置は 3 通りの形がある。世帯数が少ない町丁は、年齢の列が x で、総数は近隣の町丁の総数に含まれる。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧とファイルの URL は、2 つのページのリンクの文字から作り、ページごとに CC BY 4.0 の表示を確かめる。
"""

import calendar
import html as html_lib
import http.client
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.suita.osaka.jp/"
POPULATION_PAGE = SITE + "shisei/1019075/1019077/1005432.html"
AGE_PAGE = SITE + "shisei/1019075/1019077/1005453.html"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"

# 取り込むのは商用利用と再配布が許諾された CC BY のファイルだけ。
# ページの本文に、この文（NFKC・空白なしで比べる）が無い区画のファイルがあれば止める
LICENSE_SENTENCE = "この作品はクリエイティブ・コモンズ表示4.0国際ライセンスの下に提供されています"

# 毎回取得し直す、時点の年（直近の年から数える）の数
REFRESH_YEARS = 2

# リクエストを始める間隔（秒）と取得の再試行の回数
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "27205"
CITY_NAME = "吹田市"

ROW_CITY, ROW_TOWN = "市", "町丁"

_ERA_START = {"令和": 2018, "平成": 1988, "R": 2018, "H": 1988}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"

POPULATION_TITLES = ("町丁別人口・世帯数", "町名別人口・世帯数")
POPULATION_COLUMNS = {"総数": "population_total", "男": "population_male", "女": "population_female", "世帯数": "household_total"}
CITY_ROW_NAME = "総計"

# 秘匿の説明（シートの最後のセル）。世帯数が 1〜6 の町丁は、値を 0 にして、隣の町丁に足し上げる
SUPPRESSION_NOTICE = "下記の「町丁」を秘匿処理しています"

# 日付のセルが、月末ではなく月の初日になっているシート（原典の誤り）の、取り込む時点。
# 2013 年の Excel の 1〜7 月のシートは、日付のセルが月の初日（2013-01-01 など）で、8 月からは月末。
# シート名は「H25.1.末」で、同じ月末の年齢別人口（2013-03-31）と合計が一致するため、月末の値として取り込む。
# 取り込む時点のシートの日付のセルが月末のとき（原典が直ったとき）は止まる
MONTH_START_DATE_CELLS = {date(2013, 1, 31)}

TOTAL_GROUP = ("総数", None, None)
# 年齢の列（見出しの文字）-> (age_group, age_from, age_to)
AGE_GROUPS: list[tuple[str, str, int, int | None]] = [
    (f"{low}~{low + 4}", f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 90, 5)
] + [("90~", "90歳以上", 90, None)]
_AGE_HEADERS = (
    ["町丁名", "世帯数", "人口総数", "年少人口"]
    + [h for h, *_ in AGE_GROUPS[:3]]
    + ["生産年齢人口"]
    + [h for h, *_ in AGE_GROUPS[3:13]]
    + ["老年人口"]
    + [h for h, *_ in AGE_GROUPS[13:]]
)
# 年少人口（0〜14 歳）・生産年齢人口（15〜64 歳）・老年人口（65 歳以上）が束ねる年齢の列の位置（AGE_GROUPS の添字）
_AGE_BANDS = {"年少人口": range(0, 3), "生産年齢人口": range(3, 13), "老年人口": range(13, 19)}
AGE_CITY_NAME = "市内全域"

_POPULATION_LABEL = re.compile(r"^(平成|令和)(元|\d+)年\((\d{4})年\)(\d{1,2})月末~(\d{1,2})月末\(Excel[\d.]+KB\)$")
_AGE_LABEL = re.compile(r"^(平成|令和)(元|\d+)年\((\d{4})年\)(\d{1,2})月(\d{1,2})日現在\((Excel|PDF)[\d.]+KB\)$")
_SHEET_NAME = re.compile(r"^(H|R|平成|令和)(\d+)年?\.?(\d+)月?\.?(?:末|30)?$")
_DATE_CELL = re.compile(r"^(令和|平成)(元|\d+)年(\d{1,2})月(?:末現在|(\d{1,2})日現在)")
_AGE_TITLE_DATE = re.compile(r"(平成|令和)(元|\d+)年\((\d{4})年\)(\d{1,2})月(\d{1,2})日現在")

_DATA_LINK = re.compile(r'<a\s[^>]*href="([^"]*/_res/[^"]+\.(?:xlsx|xls|pdf))"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)

_last_request = 0.0


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    """URL の中身。前のリクエストから REQUEST_INTERVAL 秒空け、Content-Length より短ければ失敗にする。"""
    global _last_request
    delay = _last_request + REQUEST_INTERVAL - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    try:
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
            body = resp.read()
            length = resp.headers.get("Content-Length")
    finally:
        _last_request = time.monotonic()
    if length is not None and len(body) != int(length):
        raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
    return body


def _text(url: str) -> str:
    return _get(url).decode("utf-8")


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _int(value, where: str) -> int:
    """世帯数・人口のセルを 0 以上の整数にする。数値以外は止める。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"{where}: 世帯数・人口として読めないセルです: {value!r}")
    return int(value)


def _town_name(value) -> str:
    """町丁の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。制御文字や外字があれば止める。"""
    name = _compact(value)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(f"町丁の名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
    return name


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, number: str) -> int:
    return _ERA_START[era] + (1 if number == "元" else int(number))


def _sheets(data: bytes) -> dict[str, list[list]]:
    """Excel（.xls・.xlsx）のシート名 -> 行。"""
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_filelike(BytesIO(data))
    return {name: book.get_sheet_by_name(name).to_python() for name in book.sheet_names}


# ---- ページから時点とファイルの URL を集める ----


def _page_links(page_url: str, html: str) -> list[tuple[str, str]]:
    """ページの本文にあるデータのリンク（URL, リンクの文字）。

    どのリンクも、CC BY 4.0 の文より後ろの区画にあること（文より前にリンクがあれば止める）と、
    そのライセンスのリンクがあることを確かめる。
    """
    start = html.find('id="HONBUN"')
    if start < 0:
        raise RuntimeError(f"{page_url}: 本文が見つかりません")
    links: list[tuple[str, str]] = []

    def mark(match: re.Match) -> str:
        links.append((urljoin(page_url, match.group(1)), _compact(html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(2))))))
        return f"\x00{len(links) - 1}\x00"

    body = _DATA_LINK.sub(mark, html[start:])
    text = _compact(html_lib.unescape(re.sub(r"<script.*?</script>|<style.*?</style>", "", re.sub(r"<[^>]+>", "", body), flags=re.DOTALL)))
    parts = text.split(_compact(LICENSE_SENTENCE))
    if len(parts) < 2:
        raise RuntimeError(f"{page_url}: {LICENSE_SENTENCE} の文がありません")
    if "\x00" in parts[0]:
        raise RuntimeError(f"{page_url}: CC BY 4.0 の文より前にデータのリンクがあります")
    if not any(urljoin(page_url, href).startswith(LICENSE_URL) for href in re.findall(r'href="([^"]+)"', html)):
        raise RuntimeError(f"{page_url}: {LICENSE_URL} へのリンクがありません")
    if not links:
        raise RuntimeError(f"{page_url}: データのリンクがありません")
    return links


def _label_year(era: str, number: str, western: str, label: str, where: str) -> int:
    year = _era_year(era, number)
    if year != int(western):
        raise RuntimeError(f"{where}: リンクの文字の年が合いません: {label}")
    return year


def _date_of_label(match: re.Match, where: str) -> date:
    """「平成24年（2012年）3月31日現在」の正規表現の一致から日付。和暦の年と括弧の西暦が合うこと。"""
    era, number, western, month, day = match.groups()[:5]
    year = _label_year(era, number, western, match.group(0), where)
    return date(year, int(month), int(day))


def population_files(html: str, page_url: str = POPULATION_PAGE) -> dict[date, str]:
    """「毎月末町丁別人口・世帯数」のリンク（「平成25年（2013年）1月末～12月末 （Excel 293.5 KB）」）を、月末の日付 -> Excel の URL で返す。"""
    found: dict[date, str] = {}
    for url, label in _page_links(page_url, html):
        match = _POPULATION_LABEL.match(label)
        if not match or not url.endswith((".xls", ".xlsx")):
            raise RuntimeError(f"{page_url}: 読めないリンクがあります: {label} {url}")
        era, number, western, first, last = match.groups()
        year = _label_year(era, number, western, label, page_url)
        if not 1 <= int(first) <= int(last) <= 12:
            raise RuntimeError(f"{page_url}: 月の範囲が読めません: {label}")
        for month in range(int(first), int(last) + 1):
            as_of = _month_end(year, month)
            if as_of in found:
                raise RuntimeError(f"{page_url}: {as_of} のファイルが複数あります")
            found[as_of] = url
    return found


def age_files(html: str, page_url: str = AGE_PAGE) -> dict[date, str]:
    """「町丁別・年齢別人口（5歳刻み）、世帯数」のリンク（「平成24年（2012年）3月31日現在 （Excel 92.5 KB）」）を、日付 -> Excel の URL で返す。PDF は読まない。"""
    found: dict[date, str] = {}
    for url, label in _page_links(page_url, html):
        match = _AGE_LABEL.match(label)
        if not match:
            raise RuntimeError(f"{page_url}: 読めないリンクがあります: {label} {url}")
        era, number, western, month, day, kind = match.groups()
        year = _label_year(era, number, western, label, page_url)
        as_of = date(year, int(month), int(day))
        if as_of != _month_end(year, int(month)):
            raise RuntimeError(f"{page_url}: 月末ではない日付です: {label}")
        if (kind == "PDF") != url.endswith(".pdf"):
            raise RuntimeError(f"{page_url}: リンクの種類とファイルが合いません: {label} {url}")
        if kind == "PDF":
            continue
        if as_of in found:
            raise RuntimeError(f"{page_url}: {as_of} の Excel が複数あります")
        found[as_of] = url
    return found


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


# ---- 町丁別人口・世帯数 ----


def _sheet_name_month(name: str, where: str) -> tuple[int, int]:
    """シート名（「Ｒ4.1末」「H25.12.末」「R1.5.末」）の (年, 月)。"""
    match = _SHEET_NAME.match(_compact(name))
    if not match:
        raise ValueError(f"{where}: シート名が読めません: {name!r}")
    era, number, month = match.groups()
    if not 1 <= int(month) <= 12:
        raise ValueError(f"{where}: シート名の月が読めません: {name!r}")
    return _ERA_START[era] + int(number), int(month)


def _sheet_cell_month(rows: list[list], as_of: date, where: str) -> None:
    """2 行目の日付のセルが、取り込む時点の月であること（月末。MONTH_START_DATE_CELLS の時点だけは月の初日）。"""
    cells = [cell for cell in (rows[1] if len(rows) > 1 else []) if _compact(cell) != ""]
    if len(cells) != 1:
        raise ValueError(f"{where}: 2 行目の日付のセルが 1 つではありません: {cells}")
    cell = cells[0]
    if isinstance(cell, datetime):
        cell = cell.date()
    if isinstance(cell, date):
        expected = date(as_of.year, as_of.month, 1) if as_of in MONTH_START_DATE_CELLS else as_of
        if cell != expected:
            raise ValueError(f"{where}: 日付のセルが {expected} ではありません: {cell}")
        return
    match = _DATE_CELL.match(_compact(cell))
    if not match or match.group(4) is not None:
        raise ValueError(f"{where}: 日付のセルが読めません: {cell!r}")
    era, number, month, _ = match.groups()
    if (_era_year(era, number), int(month)) != (as_of.year, as_of.month):
        raise ValueError(f"{where}: 日付のセルが {as_of} の月ではありません: {cell!r}")
    if as_of in MONTH_START_DATE_CELLS:
        raise ValueError(f"{where}: {as_of} の日付のセルが月の初日ではありません（補正の表から外します）: {cell!r}")


def _suppressed(rows: list[list], names: dict[str, dict[str, int]], where: str) -> dict[str, str]:
    """シートの最後の秘匿の説明の「秘匿する町丁 → 合算する町丁」を、町丁 -> 合算先で返す。

    秘匿する町丁の行は、世帯数・人口がすべて 0 で、合算先の町丁の行があること。"""
    text = "\n".join(str(cell) for row in rows for cell in row[:1] if cell not in (None, ""))
    if _compact(SUPPRESSION_NOTICE) not in _compact(text):
        raise ValueError(f"{where}: 秘匿の説明がありません")
    pairs: dict[str, str] = {}
    for line in text.split("\n"):
        line = _compact(line)
        if "→" not in line or line.startswith("「"):
            continue
        source, destination = (_town_name(part) for part in line.split("→", 1))
        if source in pairs:
            raise ValueError(f"{where}: 秘匿する町丁が重複しています: {source}")
        pairs[source] = destination
    if not pairs:
        raise ValueError(f"{where}: 秘匿する町丁の対応が読めません")
    for source, destination in pairs.items():
        if source not in names or destination not in names:
            raise ValueError(f"{where}: 秘匿の説明の町丁が行にありません: {source} → {destination}")
        if any(names[source].values()):
            raise ValueError(f"{where}: 秘匿する町丁 {source} の値が 0 ではありません: {names[source]}")
    return pairs


def _population_sheet(rows: list[list], where: str) -> tuple[dict[str, int], list[tuple[str, dict[str, int]]]]:
    """1 シートを (総計の行の値, [(町丁の名前, 値)]) にする。値は household_total・population_total・population_male・population_female。"""
    if not rows or _compact(rows[0][0]) not in POPULATION_TITLES:
        raise ValueError(f"{where}: 題名が想定と違います: {rows[0][:1] if rows else rows}")
    header = [_compact(cell) for cell in rows[2]] if len(rows) > 2 else []
    if (
        len(header) < 5
        or header[0] != "漢字町名"
        or sorted(header[1:5]) != sorted(POPULATION_COLUMNS)
        or any(header[5:])
    ):
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    columns = {POPULATION_COLUMNS[label]: 1 + header[1:5].index(label) for label in POPULATION_COLUMNS}

    towns: list[tuple[str, dict[str, int]]] = []
    city: dict[str, int] | None = None
    seen: set[str] = set()
    for index in range(3, len(rows)):
        row = rows[index] + [None] * (5 - len(rows[index]))
        if city is not None:
            if any(_compact(cell) != "" for cell in row[1:]):
                raise ValueError(f"{where}: 総計の行のあとに値のある行があります: 行 {index + 1}")
            continue
        at = f"{where} 行 {index + 1}"
        name = _compact(row[0])
        if not name:
            raise ValueError(f"{at}: 町丁の名前が空です")
        if _compact(SUPPRESSION_NOTICE) in name:
            raise ValueError(f"{where}: 総計の行がありません")
        values = {key: _int(row[col], f"{at} {name}") for key, col in columns.items()}
        if name == CITY_ROW_NAME:
            city = values
            continue
        if values["population_male"] + values["population_female"] != values["population_total"]:
            raise ValueError(f"{at} {name}: 男 + 女が総数と合いません: {values}")
        town = _town_name(row[0])
        if town in seen:
            raise ValueError(f"{at}: 町丁の名前が重複しています: {town}")
        seen.add(town)
        towns.append((town, values))
    if city is None:
        raise ValueError(f"{where}: 総計の行がありません")
    if not towns:
        raise ValueError(f"{where}: 町丁の行がありません")
    for key in columns:
        total = sum(values[key] for _, values in towns)
        if total != city[key]:
            raise ValueError(f"{where}: 総計の {key} {city[key]} が町丁の行の和 {total} と違います")
    _suppressed(rows, dict(towns), where)
    return city, towns


def parse_population(url: str, data: bytes, wanted: set[date]) -> dict[date, list[dict]]:
    """1 つの Excel から、取り込む時点（月末）ごとの標準キーの行を作る。総計の行（市）の次に町丁の行が原典の順に続く。"""
    sheets = _sheets(data)
    months: dict[tuple[int, int], str] = {}
    for name in sheets:
        month = _sheet_name_month(name, url)
        if month in months:
            raise ValueError(f"{url}: 同じ月のシートが複数あります: {name!r}")
        months[month] = name
    result: dict[date, list[dict]] = {}
    for as_of in sorted(wanted):
        name = months.get((as_of.year, as_of.month))
        if name is None:
            raise ValueError(f"{url}: {as_of} のシートがありません")
        where = f"{url} {name.strip()}"
        rows = sheets[name]
        _sheet_cell_month(rows, as_of, where)
        city, towns = _population_sheet(rows, where)
        lines = [(ROW_CITY, "", city)] + [(ROW_TOWN, town, values) for town, values in towns]
        result[as_of] = [
            {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": order,
                "city_code": CITY_CODE,
                "city_and_county": CITY_NAME,
                "row_type": row_type,
                "street_address": town,
                "household_total": str(values["household_total"]),
                "population_total": str(values["population_total"]),
                "population_male": str(values["population_male"]),
                "population_female": str(values["population_female"]),
                "source_url": url,
            }
            for order, (row_type, town, values) in enumerate(lines, 1)
        ]
    return result


# ---- 町丁別・年齢別人口 ----


def _age_cell(value, where: str) -> int | None:
    """年齢の列のセル。数値は整数、秘匿（x）は None。それ以外は止める。"""
    if isinstance(value, bool):
        raise ValueError(f"{where}: 数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        return _int(value, where)
    if _compact(value).lower() == "x":
        return None
    raise ValueError(f"{where}: 人口として読めないセルです: {value!r}")


def _age_sheet_name(name: str, as_of: date, where: str) -> None:
    """シート名（「R8.3月末」「Ｈ26.3.末」「H25.9.30」「平成28年3月.末」）の年月が、リンクの日付と同じこと。"""
    if _sheet_name_month(name, where) != (as_of.year, as_of.month):
        raise ValueError(f"{where}: シート名 {name!r} が {as_of} の月ではありません")


def _age_header(rows: list[list], where: str) -> tuple[int, dict[str, int]]:
    """見出しの行の位置と、見出しの文字 -> 列の位置。「町丁名」から右の見出しが想定どおりであること（左の「昇順」「コード順」は読まない）。"""
    for index, row in enumerate(rows[:4]):
        if any(_compact(cell) == "町丁名" for cell in row):
            labels = [(col, _compact(cell)) for col, cell in enumerate(row) if _compact(cell) not in ("", "昇順", "コード順")]
            if [label for _, label in labels] != _AGE_HEADERS:
                raise ValueError(f"{where}: 見出しが想定と違います: {[label for _, label in labels]}")
            return index, {label: col for col, label in labels}
    raise ValueError(f"{where}: 見出しの行がありません")


def _age_row(row: list, columns: dict[str, int], at: str) -> tuple[int, int, list[int | None]]:
    """行の (世帯数, 人口総数, 19 の年齢階級の人口。秘匿は None)。

    年齢の列と、年少・生産年齢・老年人口は、すべて数値か、すべて x のどちらか。
    数値の行は、階級の和が総数と、年少・生産年齢・老年人口が束ねる階級の和と一致すること。"""
    padded = row + [None] * (max(columns.values()) + 1 - len(row))
    households = _int(padded[columns["世帯数"]], f"{at} 世帯数")
    total = _int(padded[columns["人口総数"]], f"{at} 人口総数")
    ages = [_age_cell(padded[columns[header]], f"{at} {header}") for header, *_ in AGE_GROUPS]
    bands = {band: _age_cell(padded[columns[band]], f"{at} {band}") for band in _AGE_BANDS}
    if all(age is None for age in ages) and all(value is None for value in bands.values()):
        return households, total, [None] * len(ages)
    if any(age is None for age in ages) or any(value is None for value in bands.values()):
        raise ValueError(f"{at}: 秘匿された年齢の列と数値が混ざっています")
    if sum(ages) != total:
        raise ValueError(f"{at}: 年齢階級の和 {sum(ages)} が人口総数 {total} と違います")
    for band, positions in _AGE_BANDS.items():
        if sum(ages[i] for i in positions) != bands[band]:
            raise ValueError(f"{at}: {band} が束ねる階級の和と違います")
    return households, total, ages


def parse_age(as_of: date, url: str, data: bytes) -> list[dict]:
    """1 つの Excel の年齢別人口を、標準キーの行（市内全域・町丁ごとの、総数と 19 の年齢階級）にする。

    世帯数が少ない町丁（年齢の列が x）は、年齢階級の人口が空で、総数は数値。その総数は近隣の町丁の総数に含まれている。"""
    sheets = _sheets(data)
    if len(sheets) != 1:
        raise ValueError(f"{url}: シートが 1 つではありません: {list(sheets)}")
    name, rows = next(iter(sheets.items()))
    where = f"{url} {name.strip()}"
    _age_sheet_name(name, as_of, where)
    for row in rows[:2]:
        for cell in row:
            match = _AGE_TITLE_DATE.search(_compact(cell)) if isinstance(cell, str) else None
            if match and _date_of_label(match, where) != as_of:
                raise ValueError(f"{where}: ファイルの日付が {as_of} ではありません: {cell!r}")
    header, columns = _age_header(rows, where)
    name_col = columns["町丁名"]

    entries: list[tuple[str, int, list[int | None]]] = []
    city: tuple[str, int, list[int | None]] | None = None
    seen: set[str] = set()
    notes = False
    for index in range(header + 1, len(rows)):
        row = rows[index]
        label = _compact(row[name_col]) if len(row) > name_col else ""
        leading = [_compact(cell) for cell in row[: name_col + 1] if _compact(cell) != ""]
        if leading and leading[0][0] in "*＊※":
            notes = True
            continue
        if not label:
            # 見出しと市内全域の行の間の行（（0〜14）・割合などの小見出し）は読まない
            if city is not None and any(_compact(cell) != "" for cell in row[name_col:]):
                raise ValueError(f"{where} 行 {index + 1}: 町丁の名前が空で値があります")
            continue
        if notes:
            raise ValueError(f"{where} 行 {index + 1}: 注記のあとに町丁の行があります: {label}")
        at = f"{where} 行 {index + 1} {label}"
        _, total, ages = _age_row(row, columns, at)
        if label == AGE_CITY_NAME:
            if city is not None or entries:
                raise ValueError(f"{where}: 市内全域の行が先頭にありません: 行 {index + 1}")
            if any(age is None for age in ages):
                raise ValueError(f"{at}: 市内全域の年齢が秘匿されています")
            city = ("", total, ages)
            continue
        if city is None:
            raise ValueError(f"{where}: 市内全域の行より前に町丁の行があります: 行 {index + 1}")
        town = _town_name(row[name_col])
        if town in seen:
            raise ValueError(f"{at}: 町丁の名前が重複しています: {town}")
        seen.add(town)
        entries.append((town, total, ages))
    if city is None or not entries:
        raise ValueError(f"{where}: 市内全域または町丁の行がありません")
    # 年齢が x の町丁の総数は近隣の町丁の総数に含まれるので、年齢のある町丁の総数の和が市内全域の総数と一致する
    known = sum(total for _, total, ages in entries if ages[0] is not None)
    if known != city[1]:
        raise ValueError(f"{where}: 年齢のある町丁の総数の和 {known} が市内全域の総数 {city[1]} と違います")
    for position in range(len(AGE_GROUPS)):
        known_age = sum(ages[position] for _, _, ages in entries if ages[position] is not None)
        if known_age != city[2][position]:
            raise ValueError(f"{where}: {AGE_GROUPS[position][1]} の町丁の和 {known_age} が市内全域 {city[2][position]} と違います")

    records = []
    for order, (town, total, ages) in enumerate([city, *entries], 1):
        row_type = ROW_CITY if order == 1 else ROW_TOWN
        groups = [(TOTAL_GROUP, total)] + [((label, low, high), value) for (_, label, low, high), value in zip(AGE_GROUPS, ages, strict=True)]
        for (age_group, age_from, age_to), value in groups:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": order,
                    "city_code": CITY_CODE,
                    "city_and_county": CITY_NAME,
                    "row_type": row_type,
                    "street_address": town,
                    "age_group": age_group,
                    "age_from": "" if age_from is None else str(age_from),
                    "age_to": "" if age_to is None else str(age_to),
                    "population_total": "" if value is None else str(value),
                    "source_url": url,
                }
            )
    return records


# ---- 取得 ----


def _cache_path(cache: Path, url: str) -> Path:
    """URL の「_page_/」より後ろ（ページ番号とファイル名）をファイル名にする。"""
    return cache / url.split("?")[0].split("/_page_/")[-1].replace("/", "_")


def _check_file(path: Path, url: str) -> None:
    """Excel として読める形のファイルであること（エラーページの HTML や、途中で切れたファイルを取り込まないため）。"""
    head = path.read_bytes()[:8]
    if url.endswith(".xlsx"):
        ok = head[:4] == b"PK\x03\x04"
    else:
        ok = head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    if not ok:
        raise OSError(f"{url}: Excel のファイルではありません: {head!r}")


class _Fetcher:
    """ファイルを取得してキャッシュに置く。時点の年が直近の REFRESH_YEARS 年以内のものは毎回取得し直す。"""

    def __init__(self, cache: Path, refresh_from_year: int):
        self.cache = cache
        self.refresh_from_year = refresh_from_year
        self.done: set[str] = set()

    def get(self, year: int, url: str) -> tuple[Path, str]:
        path = _cache_path(self.cache, url)
        fresh = url in self.done
        self.done.add(url)
        if fresh or (path.exists() and year < self.refresh_from_year):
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
        f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def _source_entry(kind: str, as_of: date, page: str, url: str, status: str, fetched_at: str, row_count: int) -> dict:
    return {
        "kind": kind,
        "as_of_date": as_of.isoformat(),
        "page": page,
        "url": url,
        "fetched_at": fetched_at,
        "status": status,
        "row_count": row_count,
    }


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    population_urls = population_files(_text(POPULATION_PAGE))
    age_urls = age_files(_text(AGE_PAGE))
    population_points = _select_points(population_urls)
    age_points = _select_points(age_urls)
    logger.info(f"  population points: {len(population_points)} ({population_points[0]} - {population_points[-1]})")
    logger.info(f"  age points: {len(age_points)} ({age_points[0]} - {age_points[-1]})")

    fetcher = _Fetcher(cache, max(population_points[-1], age_points[-1]).year - REFRESH_YEARS + 1)
    fetched_at = datetime.now(UTC).isoformat()
    entries, rows, age_rows = [], [], []

    by_file: dict[str, list[date]] = {}
    for as_of in population_points:
        by_file.setdefault(population_urls[as_of], []).append(as_of)
    population_names: set[str] = set()
    for url, points in by_file.items():
        path, status = fetcher.get(max(points).year, url)
        for as_of, records in parse_population(url, path.read_bytes(), set(points)).items():
            rows.extend(records)
            population_names.update(r["street_address"] for r in records if r["row_type"] == ROW_TOWN)
            entries.append(_source_entry("population", as_of, POPULATION_PAGE, url, status, fetched_at, len(records)))
            logger.info(f"  {as_of}: population {len(records)} rows")
    rows.sort(key=lambda r: (r["as_of_date"], r["row_order"]))

    for as_of in age_points:
        url = age_urls[as_of]
        path, status = fetcher.get(as_of.year, url)
        records = parse_age(as_of, url, path.read_bytes())
        unknown = {r["street_address"] for r in records if r["row_type"] == ROW_TOWN} - population_names
        if unknown:
            raise RuntimeError(f"{url}: 世帯数・人口の表に無い町丁があります: {sorted(unknown)}")
        age_rows.extend(records)
        entries.append(_source_entry("age", as_of, AGE_PAGE, url, status, fetched_at, len(records)))
        logger.info(f"  {as_of}: age {len(records)} rows")
    entries.sort(key=lambda e: (e["kind"], e["as_of_date"]))

    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, rows)
    with (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, age_rows)
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(f"  town_population: {len(rows)} rows / {len(population_points)} points")
    logger.info(f"  town_population_by_age: {len(age_rows)} rows / {len(age_points)} points")
