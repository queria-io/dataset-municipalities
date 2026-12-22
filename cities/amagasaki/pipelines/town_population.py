"""尼崎市「尼崎市の人口（町丁・年齢別世帯数及び人口［3月末データ］）」のダウンロード。

尼崎市のオープンデータ（クリエイティブ・コモンズ 表示 4.0 国際ライセンス）から、住民基本台帳による町丁別の世帯数・男女別人口・
年齢（5 歳階級）別人口を取り込む。

- 「尼崎市の人口」のページに、年ごとのページ（平成 25 年から。3 月末のデータ）が並ぶ。年のページに「町（丁）別・年齢別（5歳）世帯数及び人口」の
  Excel が 1 つあり、シートは 地区ごと（中央・小田・大庄・立花・武庫・園田）の 6 つ（ほかに表紙・目次、比較、裏表紙）。
  中央のシートの先頭に全市の合計の行、各シートの先頭に地区の合計の行がある。
- 1 行が 1 町丁（丁目は別の行）。列は世帯数・人口（総数・男・女）・年齢 5 歳階級（0～4 から 70～74 と 75 以上）。年齢不詳の列は無い。
- 町の一部が別の地区にある町丁は、地区ごとのシートに 1 行ずつ出る（水堂町 4 丁目など）。名前が複数の地区にあるときは、地区の名前を付けて区別する。
- 世帯数がきわめて少ない町丁は、すべての列が x になる（秘匿）。秘匿した数字は最寄りの町丁の行に合算されている（原典の表紙の説明）。値は NULL にする。
- 平成 24 年 7 月の住民基本台帳法の改正で、2013 年 3 月末の時点から外国人住民を含む（原典の表紙の説明）。平成 25 年のページから取り込む。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧は、ページのリンクの名前から作り、Excel の中の日付が時点と同じことを確かめる。

データソース: 尼崎市「尼崎市の人口」
https://www.city.amagasaki.hyogo.jp/op_data/1000916/1001324/1001341/index.html
"""

import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

INDEX_PAGE = "https://www.city.amagasaki.hyogo.jp/op_data/1000916/1001324/1001341/index.html"

CITY_CODE = "28202"
CITY_NAME = "尼崎市"

# 外国人住民を含む最初の年（平成 24 年 7 月の改正のあと、最初の 3 月末は 2013 年）
FIRST_YEAR = 2013

# 取り込むのは商用利用と再配布が許諾された CC BY 4.0 のページだけ。ページのライセンスの段落が、この文と CC BY 4.0 へのリンクを持たなければ止める
LICENSE_SENTENCE = "この作品はクリエイティブ・コモンズ表示4.0国際ライセンスの下に提供されています。"
LICENSE_URL = "creativecommons.org/licenses/by/4.0/"

# 同一ホストへの連続リクエストの間隔（秒）と、取得の再試行の待ち時間（秒）
REQUEST_INTERVAL = 1.2
RETRY_WAITS = (30, 90, 180)

ROW_CITY, ROW_DISTRICT, ROW_TOWN = "市", "地区", "町丁"

_ERA_START = {"令和": 2018, "平成": 1988}

# シート名 -> 地区の名前。ここに無いシートは、表紙・目次・比較・裏表紙のほかにあれば止める
AREA_SHEETS = {
    "町字別全市・中央": "中央",
    "小田": "小田",
    "大庄": "大庄",
    "立花": "立花",
    "武庫": "武庫",
    "園田": "園田",
}
_OTHER_SHEETS = {"表紙・目次", "裏表紙", "比較"}
# シートの見出し「（１）全市・中央地区」「（２）小田地区」
_SHEET_TITLES = {
    "中央": "全市・中央地区",
    "小田": "小田地区",
    "大庄": "大庄地区",
    "立花": "立花地区",
    "武庫": "武庫地区",
    "園田": "園田地区",
}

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

# 見出し（NFKC・空白除去のあと）。列は見出しの文字で決め、違えば止める
_HEADER = [
    "町(丁)",
    "世帯数",
    "総数",
    "男",
    "女",
    "0~4",
    *[f"{low}~{low + 4}" for low in range(5, 75, 5)],
    "75以上",
]
_COUNT_COLUMNS = {"household_total": 1, "population_total": 2, "population_male": 3, "population_female": 4}
_FIRST_AGE_COLUMN, _LAST_AGE_COLUMN = 5, 20

# 年齢の列 -> (age_group, age_from, age_to)
_AGE_GROUPS: list[tuple[str, int, int | None]] = [(f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 75, 5)] + [
    ("75歳以上", 75, None)
]
TOTAL_GROUP = ("総数", None, None)

# 原典で名前が空のまま出る町丁。時点・シート・行の位置ごとに、名前と世帯数・人口を限る。
# 前後の時点（2014 年と 2016 年の 3 月末）の同じ位置の町丁の名前と、世帯数・人口が近いことで決めた。
# 世帯数・人口が違う、またはこの表に無い名前の無い行があれば止まり、対象が無くなっても止まる（原典が直ったら気づけるように）
NAME_FIXES = {
    (date(2015, 3, 31), "武庫", 20): ("武庫元町3丁目", 1062, 1929),
    (date(2015, 3, 31), "武庫", 49): ("南武庫之荘12丁目", 376, 861),
}

# 原典に紛れ込んだ名前の無い行。時点・シート・行の位置ごとに、空でないセル（列 -> 値）を限って読み飛ばす。
# 値が違う、またはこの表に無い名前の無い行があれば止まり、対象が無くなっても止まる（原典が直ったら気づけるように）。
# - 2021〜2023 年 3 月末: 2021 年 3 月末の全市・地区の合計の行が、見出しの下に隠れて残っている（2022・2023 年は 2021 年の値のまま）
# - 2013〜2020 年 3 月末の立花: 見出しの下の 2 つのセルに「.」
# - 2020・2021 年 3 月末の園田: 行の途中の 1 つのセルに 0
_STALE_2021 = {
    "町字別全市・中央": {
        5: [238433, 461988, 224538, 237450, 17398, 17409, 18212, 18911, 23152, 26943, 26798, 27784, 30688, 38165, 35248, 29279, 24416, 25992, 34406, 67187],
        7: [29864, 52752, 26362, 26390, 1391, 1549, 1815, 2102, 2829, 3166, 2819, 2736, 3289, 4408, 4088, 3506, 3024, 3350, 4420, 8260],
    },
    "小田": {5: [38698, 74787, 36374, 38413, 2848, 2999, 2891, 2898, 3454, 4039, 4168, 4547, 4931, 6107, 5618, 4606, 4044, 4324, 5600, 11713]},
    "大庄": {5: [27789, 52891, 26102, 26789, 1725, 1789, 1977, 2153, 2586, 2794, 2729, 2763, 3274, 4116, 3874, 3283, 2914, 3169, 4427, 9318]},
    "立花": {5: [55928, 107996, 51914, 56082, 3823, 3920, 4323, 4474, 5506, 6420, 6205, 6469, 7336, 9042, 8326, 6877, 5726, 6189, 8085, 15275]},
    "武庫": {5: [37499, 76218, 36235, 39983, 3148, 3181, 3226, 3287, 3708, 4252, 4406, 4743, 5132, 6232, 5984, 5083, 3984, 4031, 5405, 10416]},
    "園田": {5: [48655, 97344, 47551, 49793, 4463, 3971, 3980, 3997, 5069, 6272, 6471, 6526, 6726, 8260, 7358, 5924, 4724, 4929, 6469, 12205]},
}
STRAY_ROWS: dict[tuple[date, str, int], dict[int, object]] = {
    (date(year, 3, 31), sheet, index): dict(enumerate(values, 1))
    for year in (2021, 2022, 2023)
    for sheet, rows in _STALE_2021.items()
    for index, values in rows.items()
}
STRAY_ROWS |= {(date(year, 3, 31), "立花", 5): {14: ".", 16: "."} for year in range(2013, 2021)}
STRAY_ROWS |= {(date(year, 3, 31), "園田", 75): {2: 0} for year in (2020, 2021)}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_last_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身を取得する。前のリクエストから REQUEST_INTERVAL 秒空け、403・429・5xx・接続の失敗は待ってやり直す。"""
    global _last_request
    waits = list(RETRY_WAITS)
    while True:
        delay = _last_request + REQUEST_INTERVAL - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (HTTPError, URLError, TimeoutError, OSError) as e:
            retryable = not isinstance(e, HTTPError) or e.code in (403, 429) or e.code >= 500
            if not retryable or not waits:
                raise
            wait = waits.pop(0)
            logger.warning(f"  {url}: {e}。{wait} 秒待ってやり直します")
            time.sleep(wait)
        finally:
            _last_request = time.monotonic()


def _text(url: str) -> str:
    return _get(url).decode("utf-8")


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


# ---- ページをたどって時点とファイルの URL を集める ----


def _era_year(era: str, number: str) -> int:
    return _ERA_START[era] + (1 if number == "元" else int(number))


def _plain(html: str) -> str:
    """HTML のタグを除いたテキスト（NFKC・空白なし）。"""
    return _compact(unescape(re.sub(r"<[^>]+>", "", html)))


_LINK = re.compile(r'<a\s[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
_YEAR_PAGE_TITLE = re.compile(r"(令和|平成)(元|\d+)年尼崎市の人口\(町丁・年齢別世帯数及び人口")


def year_pages(index_html: str) -> dict[int, str]:
    """「尼崎市の人口」のページから、年（3 月末の時点の年。FIRST_YEAR から）-> 年のページの URL。
    リンクの名前が「…年尼崎市の人口（町丁・年齢別世帯数及び人口）〔3月末データ〕」のものだけ。同じ年が複数あれば止める。"""
    found: dict[int, str] = {}
    for href, inner in _LINK.findall(index_html):
        title = _plain(inner)
        match = _YEAR_PAGE_TITLE.match(title)
        if not match:
            continue
        if "3月末" not in title:
            raise RuntimeError(f"{INDEX_PAGE}: 3 月末のデータではありません: {title}")
        year = _era_year(*match.groups())
        if year < FIRST_YEAR:
            continue
        url = urljoin(INDEX_PAGE, href)
        if year in found and found[year] != url:
            raise RuntimeError(f"{INDEX_PAGE}: {year} 年のページが複数あります")
        found[year] = url
    if not found:
        raise RuntimeError(f"{INDEX_PAGE}: 年のページがありません")
    return dict(sorted(found.items()))


def _license_ok(html: str) -> bool:
    """ライセンスの段落（class="license"）が、CC BY 4.0 へのリンクと「この作品は…ライセンスの下に提供されています。」の文を持つ。"""
    for block in re.findall(r'<p class="license">(.*?)</p>', html, re.DOTALL):
        if LICENSE_URL in block and _plain(block).endswith(_compact(LICENSE_SENTENCE)):
            return True
    return False


def workbook_url(page_url: str, html: str) -> str:
    """年のページの、町（丁）別・年齢別（5歳）世帯数及び人口の Excel の URL。ライセンスの段落が無ければ止める。"""
    if not _license_ok(html):
        raise RuntimeError(f"{page_url}: CC BY 4.0 のライセンスの段落（{LICENSE_SENTENCE}）がありません")
    urls = []
    for href, inner in _LINK.findall(html):
        title = _plain(inner)
        if re.search(r"\.xlsx?$", href, re.IGNORECASE) and "町(丁)別・年齢" in title and "世帯数及び人口" in title:
            urls.append(urljoin(page_url, href))
    if len(urls) != 1:
        raise RuntimeError(f"{page_url}: 町（丁）別・年齢別世帯数及び人口の Excel が 1 つではありません: {urls}")
    return urls[0]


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


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す（.xls は xlrd、.xlsx は openpyxl）。"""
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


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and _compact(value) == "")


# 0 を「-」で書いている時点（2025 年 3 月末の Excel）。ほかの時点で「-」があれば止める
DASH_AS_ZERO = {date(2025, 3, 31)}


def _cell(value, as_of: date, where: str) -> int | None:
    """世帯数・人口のセルを整数にする。x（秘匿）は None。「-」は DASH_AS_ZERO の時点だけ 0。ほかは止める。"""
    if isinstance(value, str):
        text = _compact(value).lower()
        if text == "x":
            return None
        if text == "-" and as_of in DASH_AS_ZERO:
            return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"{where}: 世帯数・人口として読めないセルです: {value!r}")
    return int(value)


def _town_name(value: str) -> tuple[str, str | None]:
    """町丁の名前と、注記の印。空白を除き、数字を半角にそろえる（NFKC）。末尾の「(番号)」と先頭の「※」は注記の印なので名前から除く。
    制御文字や外字があれば止める。"""
    name = _compact(value)
    mark = None
    if name.startswith("※"):
        name, mark = name[1:], "※"
    else:
        found = re.search(r"\((\d+)\)$", name)
        if found:
            name, mark = name[: found.start()], found.group(1)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(f"町丁の名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
    if not name:
        raise ValueError(f"町丁の名前が空です: {value!r}")
    return name, mark


_DATE = re.compile(r"住民基本台帳人口(令和|平成)(元|\d+)年(\d+)月(\d+)日現在")


def _sheet_date(rows: list[list], header: int, area: str, where: str) -> date:
    """シートの見出し「（１）全市・中央地区」と、同じ行の「(住民基本台帳人口 令和８年３月３１日現在)」を読んで、集計時点を返す。"""
    for row in rows[:header]:
        label = _compact(row[0]) if row else ""
        match = re.fullmatch(r"\(\d\)(.+)", label)
        if not match:
            continue
        if match.group(1) != _SHEET_TITLES[area]:
            raise ValueError(f"{where}: シートの見出しが {_SHEET_TITLES[area]} ではありません: {row[0]!r}")
        dates = [m for cell in row[1:] if (m := _DATE.fullmatch(_compact(cell).strip("()")))]
        if len(dates) != 1:
            raise ValueError(f"{where}: シートの見出しに集計時点が 1 つありません: {row}")
        era, number, month, day = dates[0].groups()
        return date(_era_year(era, number), int(month), int(day))
    raise ValueError(f"{where}: シートの見出しがありません")


def _header_row(rows: list[list], where: str) -> int:
    for index, row in enumerate(rows[:12]):
        if row and _compact(row[0]) == "町(丁)":
            header = [_compact(cell) for cell in row[: len(_HEADER)]]
            if header != _HEADER:
                raise ValueError(f"{where}: 見出しが想定と違います: {header}")
            return index
    raise ValueError(f"{where}: 見出しの行がありません")


def _page_number(row: list) -> bool:
    """ページ番号だけの行（先頭のセルが数字、ほかに数字が 1 つあってもよい）。"""
    if not row or not re.fullmatch(r"\d+(\.0+)?", _compact(row[0])):
        return False
    others = [cell for cell in row[1:] if not _blank(cell)]
    return len(others) <= 1 and all(re.fullmatch(r"\d+(\.0+)?", _compact(cell)) for cell in others)


def parse_sheet(rows: list[list], area: str, as_of: date, sheet_name: str, where: str, used: set | None = None) -> dict:
    """地区のシートを {"city": 全市の合計の行 or None, "district": 地区の合計の行, "towns": [町丁の行]} にする。
    行は {"name", "household_total", "population_total", "population_male", "population_female", "ages": [16 列]}。
    秘匿（すべての列が x）の行は、値がすべて None。"""
    used = used if used is not None else set()
    header = _header_row(rows, where)
    found = _sheet_date(rows, header, area, where)
    if found != as_of:
        raise ValueError(f"{where}: シートの集計時点 {found} が {as_of} と違います")

    city_row, district_row, towns, notes, marks = None, None, [], set(), set()
    width = _LAST_AGE_COLUMN + 1
    for index in range(header + 1, len(rows)):
        row = rows[index] + [None] * (width - len(rows[index]))
        if all(_blank(cell) for cell in row):
            continue
        label = _compact(row[0])
        at = f"{where} 行 {index + 1}"
        if any(not _blank(cell) for cell in row[width:]):
            raise ValueError(f"{at}: 表の右に値があります: {row[width:]}")
        if _page_number(row):
            continue
        key = (as_of, sheet_name, index)
        if not label:
            cells = {j: cell for j, cell in enumerate(row[1:width], 1) if not _blank(cell)}
            if key in NAME_FIXES:
                name, household, population = NAME_FIXES[key]
                if cells.get(1) != household or cells.get(2) != population:
                    raise ValueError(f"{at}: 名前の無い行の値が想定と違います: {cells}")
                used.add(key)
                row = [name, *row[1:]]
                label = name
            elif STRAY_ROWS.get(key) == cells:
                used.add(key)
                continue
            else:
                raise ValueError(f"{at}: 名前の無い行が読めません: {cells}")
        if all(_blank(cell) for cell in row[1:width]):
            note = re.match(r"\((\d+)\)", label) or re.match(r"※", label)
            if not note:
                raise ValueError(f"{at}: 値の無い行が注記ではありません: {label!r}")
            notes.add(note.group(1) if note.groups() else "※")
            continue

        values = [_cell(cell, as_of, f"{at} {label}") for cell in row[1:width]]
        record = {key_: values[col - 1] for key_, col in _COUNT_COLUMNS.items()}
        record["ages"] = values[_FIRST_AGE_COLUMN - 1 : _LAST_AGE_COLUMN]

        if label == "全市総数":
            if area != "中央" or city_row is not None or district_row is not None or towns:
                raise ValueError(f"{at}: 全市総数の行が中央のシートの先頭にありません")
            if None in values:
                raise ValueError(f"{at}: 全市総数の行が秘匿されています")
            record["name"] = ""
            city_row = record
        elif label.endswith("地区合計"):
            if label != f"{area}地区合計" or district_row is not None or towns:
                raise ValueError(f"{at}: 地区の合計の行 {label!r} が {area} のシートの先頭にありません")
            if None in values:
                raise ValueError(f"{at}: 地区の合計の行が秘匿されています")
            if area == "中央" and city_row is None:
                raise ValueError(f"{at}: 全市総数の行が地区の合計の行の前にありません")
            record["name"] = f"{area}地区"
            district_row = record
        else:
            if district_row is None:
                raise ValueError(f"{at}: 地区の合計の行の前に町丁の行があります: {label!r}")
            record["name"], mark = _town_name(row[0])
            if mark:
                marks.add(mark)
            if any(t["name"] == record["name"] for t in towns):
                raise ValueError(f"{at}: 町丁の名前が地区の中で重複しています: {record['name']}")
            towns.append(record)
    if district_row is None or not towns:
        raise ValueError(f"{where}: 地区の合計の行または町丁の行がありません")
    if area == "中央" and city_row is None:
        raise ValueError(f"{where}: 全市総数の行がありません")
    if marks - notes:
        raise ValueError(f"{where}: 注記の無い番号が付いた町丁があります: {sorted(marks - notes)}")
    return {"city": city_row, "district": district_row, "towns": towns}


def parse_workbook(path: Path, as_of: date, where: str, used: set | None = None) -> dict:
    """1 時点の Excel を {"city": 全市, "districts": [(地区, 地区の合計, [町丁])]} にする。
    シート名が想定（AREA_SHEETS と表紙・目次・比較・裏表紙）と違えば止める。"""
    sheets = {}
    for name, rows in _sheets(path):
        key = name.strip()
        if key in _OTHER_SHEETS:
            continue
        if key not in AREA_SHEETS:
            raise ValueError(f"{where}: 想定していないシートがあります: {name!r}")
        if key in sheets:
            raise ValueError(f"{where}: シートが重複しています: {name!r}")
        sheets[key] = rows
    if set(sheets) != set(AREA_SHEETS):
        raise ValueError(f"{where}: 地区のシートがそろっていません: {sorted(set(AREA_SHEETS) - set(sheets))}")
    blocks = {
        AREA_SHEETS[name]: parse_sheet(sheets[name], AREA_SHEETS[name], as_of, name, f"{where} {name}", used)
        for name in AREA_SHEETS
    }
    districts = [(area, block["district"], block["towns"]) for area, block in blocks.items()]
    return {"city": blocks["中央"]["city"], "districts": districts}


# 町の一部が別の地区にある町丁（複数の地区のシートに出る名前）。どの時点でも「（立花地区）」のように地区の名前を付ける。
# 名前が後から変わらないよう、表で決める。表に無い名前が複数の地区に出たら止まる（表に足すと、その町丁は全時点の名前が変わる）。
SPLIT_TOWNS = frozenset({
    "下坂部4丁目", "南塚口町5丁目", "南塚口町6丁目", "大物町1丁目", "東大物町1丁目",
    "武庫之荘本町3丁目", "水堂町4丁目", "西立花町2丁目", "西立花町3丁目",
})


def split_names(books: list[dict], known: frozenset[str] = SPLIT_TOWNS) -> set[str]:
    """地区の名前を付ける町丁の名前。known に無い名前が、どれかの時点で複数の地区のシートに出たら止める。"""
    seen: dict[str, set[str]] = {}
    for book in books:
        for area, _, towns in book["districts"]:
            for town in towns:
                seen.setdefault(town["name"], set()).add(area)
    found = {name for name, areas in seen.items() if len(areas) > 1}
    if found - known:
        raise RuntimeError(f"複数の地区に出る町丁が SPLIT_TOWNS にありません: {sorted(found - known)}")
    return set(known)


# ---- 行の組み立て ----


def _lines(book: dict, split: set[str]) -> list[tuple[str, dict]]:
    """全市の合計の行、地区の合計の行とその地区の町丁の行の順に、(row_type, 行) を並べる。
    split の名前（複数の地区に出る町丁）には、「（立花地区）」のように地区の名前を付けて区別する。"""
    lines = [(ROW_CITY, book["city"])]
    for area, district, towns in book["districts"]:
        lines.append((ROW_DISTRICT, district))
        lines += [
            (ROW_TOWN, town | {"name": f"{town['name']}（{area}地区）"} if town["name"] in split else town)
            for town in towns
        ]
    return lines


def _text_value(value: int | None) -> str:
    return "" if value is None else str(value)


def _population_records(as_of: date, book: dict, url: str, split: set[str]) -> list[dict]:
    records = []
    for row_order, (row_type, row) in enumerate(_lines(book, split), 1):
        records.append(
            {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": row_order,
                "city_code": CITY_CODE,
                "city_and_county": CITY_NAME,
                "row_type": row_type,
                "street_address": row["name"],
                "household_total": _text_value(row["household_total"]),
                "population_total": _text_value(row["population_total"]),
                "population_male": _text_value(row["population_male"]),
                "population_female": _text_value(row["population_female"]),
                "source_url": url,
            }
        )
    return records


def _age_records(as_of: date, book: dict, url: str, split: set[str]) -> list[dict]:
    records = []
    for row_order, (row_type, row) in enumerate(_lines(book, split), 1):
        groups = [(TOTAL_GROUP, row["population_total"])] + list(zip(_AGE_GROUPS, row["ages"], strict=True))
        for (age_group, age_from, age_to), value in groups:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": row_order,
                    "city_code": CITY_CODE,
                    "city_and_county": CITY_NAME,
                    "row_type": row_type,
                    "street_address": row["name"],
                    "age_group": age_group,
                    "age_from": "" if age_from is None else str(age_from),
                    "age_to": "" if age_to is None else str(age_to),
                    "population_total": _text_value(value),
                    "source_url": url,
                }
            )
    return records


def build_records(as_of: date, book: dict, url: str, split: set[str]) -> tuple[list[dict], list[dict]]:
    """1 時点の (町丁別の世帯数と人口の行, 年齢別人口の行)。"""
    return _population_records(as_of, book, url, split), _age_records(as_of, book, url, split)


# ---- 取得 ----


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def build_all(files: dict[date, tuple[str, Path]]) -> tuple[list[dict], list[dict], dict[date, int]]:
    """時点 -> (URL, ファイルのパス) から、全時点の (町丁別の世帯数と人口の行, 年齢別人口の行, 時点ごとの行数) を作る。
    原典の例外の対応表（NAME_FIXES・STRAY_ROWS）の、取り込む時点の行が使われなければ止める。"""
    used: set = set()
    books = {as_of: parse_workbook(path, as_of, url, used) for as_of, (url, path) in files.items()}
    missing = {key for key in NAME_FIXES.keys() | STRAY_ROWS.keys() if key[0] in files} - used
    if missing:
        raise RuntimeError(f"原典の例外の対応表に、対象が無くなった行があります: {sorted(missing)}")
    split = split_names(list(books.values()))
    rows, age_rows, counts = [], [], {}
    for as_of, book in books.items():
        population, age = build_records(as_of, book, files[as_of][0], split)
        rows.extend(population)
        age_rows.extend(age)
        counts[as_of] = len(population)
    return rows, age_rows, counts


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    files_dir = dest / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    pages = year_pages(_text(INDEX_PAGE))
    points = _select_points(date(year, 3, 31) for year in pages)
    fetched_at = datetime.now(UTC).isoformat()
    logger.info(f"  points: {len(points)} ({points[0]} - {points[-1]})")

    files, entries = {}, []
    for as_of in points:
        page = pages[as_of.year]
        url = workbook_url(page, _text(page))
        path = files_dir / f"{as_of.isoformat()}{Path(url).suffix.lower()}"
        path.write_bytes(_get(url))
        files[as_of] = (url, path)
        entries.append(
            {
                "as_of_date": as_of.isoformat(),
                "page": page,
                "url": url,
                "fetched_at": fetched_at,
                "status": "downloaded",
            }
        )
    rows, age_rows, counts = build_all(files)
    for entry in entries:
        entry["row_count"] = counts[date.fromisoformat(entry["as_of_date"])]
        logger.info(f"  {entry['as_of_date']}: {entry['row_count']} rows")

    _write(dest / _OUTPUT_FILENAME, rows)
    _write(dest / _AGE_OUTPUT_FILENAME, age_rows)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(rows)} rows / {len(points)} points")
    logger.info(f"  town_population_by_age: {len(age_rows)} rows / {len(points)} points")
