"""甲府市「住民基本台帳人口・世帯数」のダウンロード。

甲府市のオープンデータカタログサイトに載っているデータ（クリエイティブ・コモンズ表示 4.0 国際）。
1 つのページに次の 3 種類のファイルがある。ファイル名の付け方は年で違うので、ファイルの時点はページの見出しと表の
位置（左上から 1 月、2 月、…）で決める。

- 町丁別人口・世帯数（月末ごと）: 町名・世帯数・男・女・計（列の順は時期で違う）。最後の行が全市の「合計」（2008 年は「計」）。
- 町別・年齢別・男女別人口（毎年 3 月末）: 町ごとの表が縦に並ぶ。左の列が 0〜60 歳、右の列が 61 歳以上。
  全市の表（「合計」「甲府市」）が最後にあるファイルと、無いファイルがある。
- 年齢男女別人口（月末ごと）: 全市の各歳の人口。全市の表が無い町別のファイルの市の行に使う。

町別の年齢の表は、同じ日の町丁別の人口と全市の年齢の表に照らし、町丁別の人口と合わない町と性の年齢ごとの値は
NULL にする（reconcile）。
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

SITE = "https://www.city.kofu.lg.jp"
PAGE = SITE + "/k027/p005772.html"
CATALOG_PAGE = SITE + "/k012/p006326.html"
# オープンデータカタログサイトに、この文（NFKC・空白なしで比べる）とライセンスと統計のページへのリンクが無ければ止める
LICENSE_SENTENCE = "本ページで公開されているデータはクリエイティブ・コモンズ表示4.0国際ライセンスのもとに提供されています。"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/legalcode.ja"

# 毎回取得し直すファイルの年（直近の年から数える）の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.5
RETRIES = 5

CITY_CODE = "19201"
CITY_NAME = "甲府市"

ROW_CITY = "市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_TOP = 100
AGE_GROUPS: list[tuple[str, int | None, int | None]] = (
    [(AGE_TOTAL, None, None)] + [(f"{a}歳", a, a) for a in range(AGE_TOP)] + [(f"{AGE_TOP}歳以上", AGE_TOP, None)]
)

_CITY_BLOCKS = {"合計", CITY_NAME}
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


def _town_name(value) -> str:
    """町丁の名前。NFKC・空白なしにし、漢数字の丁目（2008 年のファイル）はほかの年と同じ算用数字にする。"""
    return re.sub(
        r"([一二三四五六七八九])丁目", lambda m: f"{'一二三四五六七八九'.index(m[1]) + 1}丁目", _compact(value)
    )


def _text(fragment: str) -> str:
    return _compact(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def check_license(catalog: str) -> None:
    path = PAGE.removeprefix(SITE)
    if (
        _compact(LICENSE_SENTENCE) not in _text(catalog)
        or f'href="{LICENSE_URL}"' not in catalog
        or f'href="{path}"' not in catalog
    ):
        raise RuntimeError(f"{CATALOG_PAGE}: ライセンス（CC BY 4.0）の表示か統計のページへのリンクがありません")


_ERA = {"平成": 1988, "令和": 2018}
_ERA_YEAR = r"(平成|令和)(元|\d+)年"


def _year(era: str, number: str) -> int:
    return _ERA[era] + (1 if number == "元" else int(number))


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _excel_links(fragment: str, labelled: bool) -> list[str]:
    """Excel へのリンク。labelled は「Excel」と書かれたリンクだけ（月の表には、表示の崩れた余分なリンクがある）。"""
    links = []
    for href, label in re.findall(r'<a [^>]*href="([^"]+\.xlsx?)"[^>]*>(.*?)</a>', fragment, re.S):
        if not labelled or "Excel" in label:
            links.append(urljoin(PAGE, href))
    return list(dict.fromkeys(links))


def listing(page: str) -> tuple[dict[date, str], dict[date, str], dict[date, str]]:
    """時点 -> URL。町丁別人口・世帯数、町別の年齢別人口、全市の年齢男女別人口の 3 つを返す。"""
    town: dict[date, str] = {}
    age: dict[date, str] = {}
    city_age: dict[date, str] = {}
    sections = re.split(r"<h3[^>]*>", page)[1:]
    for section in sections:
        heading, _, rest = section.partition("</h3>")
        heading = _text(heading)
        table = re.search(r"<table.*?</table>", rest, re.S)
        monthly = re.fullmatch(_ERA_YEAR + r"(町丁別人口・世帯数|年齢男女別人口)\(各月末日現在\)", heading)
        yearly = re.fullmatch(
            _ERA_YEAR + r"町別・年齢別・男女別人口\(" + _ERA_YEAR + r"(\d+)月末日現在\)", heading
        )
        if not monthly and not yearly:
            if "人口" in heading:
                raise ValueError(f"{PAGE}: 想定にない見出しです: {heading}")
            continue
        if not table:
            raise ValueError(f"{PAGE}: 表がありません: {heading}")
        if yearly:
            as_of = _month_end(_year(yearly[3], yearly[4]), int(yearly[5]))
            links = _excel_links(table[0], labelled=False)
            if len(links) != 1 or as_of in age:
                raise ValueError(f"{PAGE}: ファイルが 1 つではありません: {heading} {links}")
            age[as_of] = links[0]
            continue
        year = _year(monthly[1], monthly[2])
        files = town if monthly[3] == "町丁別人口・世帯数" else city_age
        months = [_text(c) for c in re.findall(r"<th[^>]*>(.*?)</th>", table[0], re.S)]
        cells = re.findall(r"<td[^>]*>(.*?)</td>", table[0], re.S)
        if months != [f"{m}月" for m in range(1, 13)] or len(cells) != 12:
            raise ValueError(f"{PAGE}: 月の表が想定と違います: {heading} {months}")
        for month, cell in enumerate(cells, 1):
            links = _excel_links(cell, labelled=True)
            if len(links) > 1:
                raise ValueError(f"{PAGE}: ファイルが複数あります: {heading} {month}月 {links}")
            if links:
                files[_month_end(year, month)] = links[0]
    return town, age, city_age


def page_totals(page: str) -> tuple[date, list[int]] | None:
    """ページの先頭の表の (「◯月1日現在」の日付, [世帯数, 男, 女, 人口])。読めなければ None。"""
    text = _text(page)
    match = re.search(
        r"人口([\d,]+)世帯数([\d,]+)男([\d,]+)女([\d,]+)※" + _ERA_YEAR + r"(\d+)月1日現在", text
    )
    if not match:
        return None
    population, households, male, female = [int(match[i].replace(",", "")) for i in range(1, 5)]
    return date(_year(match[5], match[6]), int(match[7]), 1), [households, male, female, population]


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


def read_book(data: bytes) -> list[list]:
    """データのある唯一のシートの行。"""
    if data.startswith(b"PK"):
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        sheets = [
            [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
            for sheet in book.worksheets
        ]
    else:
        book = xlrd.open_workbook(file_contents=data)
        sheets = [[sheet.row_values(i) for i in range(sheet.nrows)] for sheet in book.sheets()]
    filled = [rows for rows in sheets if any(_compact(v) for row in rows for v in row)]
    if len(filled) != 1:
        raise ValueError(f"データのあるシートが {len(filled)} 枚あります")
    return filled[0]


def _integer(value, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"{where}: 人数が 0 以上の整数ではありません: {value!r}")
    return int(value)


def parse_town(rows: list[list], where: str) -> tuple[list[int], list[tuple[str, list[int]]]]:
    """町丁別人口・世帯数。(全市の値, [(町丁, 値)])。値は世帯数・男・女・人口。"""
    filled = [(i, row) for i, row in enumerate(rows) if any(_compact(v) for v in row)]
    header = [_compact(v) for v in filled[0][1]]
    labels = ["町名", "世帯数", "男", "女", "計"]
    if header[0] != "町名" or sorted(header[:5]) != sorted(labels) or any(header[5:]):
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    columns = [header.index(label) for label in labels[1:]]
    city, towns = None, []
    for index, row in filled[1:]:
        spot = f"{where} {index + 1}行目"
        name = _town_name(row[0])
        if city is not None or not name or any(_compact(v) for v in row[5:]):
            raise ValueError(f"{spot}: 行が想定と違います: {row}")
        cells = [row[c] for c in columns]
        # 人口が 0 の町は、世帯数が空欄のことがある
        if cells[0] == "" and cells[1:] == [0, 0, 0]:
            cells[0] = 0
        values = [_integer(c, spot) for c in cells]
        if values[1] + values[2] != values[3]:
            raise ValueError(f"{spot}: 男女の和が人口と合いません: {name}")
        if name in ("合計", "計"):
            city = values
        else:
            towns.append((name, values))
    if city is None or not towns:
        raise ValueError(f"{where}: 合計の行がありません")
    if [sum(column) for column in zip(*(v for _, v in towns))] != city:
        raise ValueError(f"{where}: 町丁の和が合計の行と合いません")
    if len({name for name, _ in towns}) != len(towns):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
    return city, towns


def _dates(rows: list[list]) -> set[date]:
    found = set()
    for row in rows:
        for cell in row:
            if isinstance(cell, str) and "現在" in cell:
                match = re.search(_ERA_YEAR + r"(\d+)月(\d+)日現在", _compact(cell))
                if match:
                    found.add(date(_year(match[1], match[2]), int(match[3]), int(match[4])))
    return found


def _age_values(cells: list, where: str) -> list[int]:
    """[男, 女, 計]。原典の空欄は 0 とし、reconcile の照合に任せる。"""
    return [0 if cell == "" else _integer(cell, where) for cell in cells]


def parse_age(rows: list[list], as_of: date, where: str) -> tuple[dict | None, dict[str, dict]]:
    """町別・年齢別・男女別人口。(全市の表 または None, 町 -> 表)。表は 年齢 -> [男, 女, 計]。"""
    if _dates(rows) != {as_of}:
        raise ValueError(f"{where}: ファイルの日付が時点 {as_of} と違います: {sorted(_dates(rows))}")
    city, towns = None, {}
    for head, header in enumerate(rows):
        columns = [j for j, cell in enumerate(header) if _compact(cell) == "年齢"]
        if not columns:
            continue
        spot = f"{where} {head + 1}行目"
        if len(columns) != 2:
            raise ValueError(f"{spot}: 見出しが想定と違います")
        name = None
        for index in range(head - 1, max(head - 5, -1), -1):
            words = [
                _compact(c) for c in rows[index]
                if isinstance(c, str) and _compact(c) and not re.search(r"大字名|現在|年齢・男女別|^NG$|数式", _compact(c))
            ]
            if words:
                name = _town_name(words[0])
                break
        ages: dict[int, list[int]] = {}
        closed = False
        for row in rows[head + 1 : head + 62]:
            row = list(row) + [""] * (columns[1] + 4)
            for column in columns:
                if _compact(row[column]) == "合計":
                    closed = True
                elif isinstance(row[column], (int, float)):
                    age = _integer(row[column], spot)
                    if age in ages:
                        raise ValueError(f"{spot}: 年齢が重複しています: {age}")
                    ages[age] = _age_values(row[column + 1 : column + 4], f"{spot} {age}歳")
        if name is None or not closed or len(ages) <= AGE_TOP or sorted(ages) != list(range(len(ages))):
            raise ValueError(f"{spot}: 町の表が想定と違います: {name!r}（{len(ages)} 歳分）")
        if name in _CITY_BLOCKS:
            if city is not None:
                raise ValueError(f"{spot}: 全市の表が複数あります")
            city = ages
        elif name in towns:
            raise ValueError(f"{spot}: 同じ町の表が複数あります: {name}")
        else:
            towns[name] = ages
    if not towns:
        raise ValueError(f"{where}: 町の表がありません")
    return city, towns


def parse_city_age(rows: list[list], as_of: date, where: str) -> dict:
    """全市の年齢男女別人口。年齢 -> [男, 女, 計]。"""
    if _dates(rows) != {as_of}:
        raise ValueError(f"{where}: ファイルの日付が時点 {as_of} と違います: {sorted(_dates(rows))}")
    ages: dict[int, list[int]] = {}
    for row in rows:
        row = list(row) + [""] * 9
        for column in (0, 5):
            if isinstance(row[column], (int, float)):
                age = _integer(row[column], where)
                ages[age] = _age_values(row[column + 1 : column + 4], f"{where} {age}歳")
    if len(ages) <= AGE_TOP or sorted(ages) != list(range(len(ages))):
        raise ValueError(f"{where}: 年齢の行が想定と違います")
    return ages


# ---- 町の年齢の表を照らす ----


def _is_gaiji(char: str) -> bool:
    return unicodedata.category(char) in ("Co", "Cn")


def match_names(names: list[str], town_names: list[str]) -> dict[str, str]:
    """年齢の表の町の名前 -> 町丁別人口の町の名前。外字（私用領域の文字）は、ほかの文字が同じ唯一の町に合わせる。"""
    matched = {}
    for name in names:
        pattern = "".join("." if _is_gaiji(c) else re.escape(c) for c in name)
        found = [t for t in town_names if re.fullmatch(pattern, t)]
        if len(found) != 1 or found[0] in matched.values():
            raise ValueError(f"町丁別人口の町に対応が付きません: {name!r} {found}")
        matched[name] = found[0]
    return matched


def reconcile(
    blocks: dict[str, dict], city: dict, town: tuple[list[int], list[tuple[str, list[int]]]], where: str
) -> tuple[dict, dict[str, dict]]:
    """町の年齢の表を、同じ日の町丁別人口と全市の年齢の表に照らす。(全市の表, 町丁の順の町の表) を返す。

    男と女のそれぞれで、年齢の和が町丁別人口と違う町は、その性の年齢ごとの値と男女計を None にする（値は推定しない）。
    違う町が同じ性に 2 つ以上あるときは止まる。違う町が無いときは、町の和が年齢ごとに全市の値と一致しなければ止まる。違う町があるときは、ほかの町の和を
    全市の値から引いた残りが、どの年齢も 0 以上で、合計が違う町の町丁別人口の和と一致しなければ止まる。
    """
    town_city, towns = town
    totals = dict(towns)
    names = match_names(list(blocks), list(totals))
    size = max(len(table) for table in [city, *blocks.values()])

    def padded(table: dict) -> dict:
        return {age: list(table.get(age, [0, 0, 0])) for age in range(size)}

    tables = {names[name]: padded(table) for name, table in blocks.items()}
    for name, values in towns:
        if name not in tables:
            if values[3] != 0:
                raise ValueError(f"{where}: 年齢の表が無い町があります: {name}")
            tables[name] = padded({})
    city = padded(city)
    if any(male + female != total for male, female, total in city.values()):
        raise ValueError(f"{where}: 全市の年齢の表の男女の和が合いません")
    differ: dict[int, list[str]] = {}
    for sex, column in ((0, 1), (1, 2)):
        if sum(city[a][sex] for a in city) != town_city[column]:
            raise ValueError(f"{where}: 全市の年齢の表の和が町丁別人口と合いません")
        differ[sex] = [n for n, t in tables.items() if sum(t[a][sex] for a in t) != totals[n][column]]
        if len(differ[sex]) > 1:
            raise ValueError(f"{where}: 町丁別人口と合わない町が同じ性に複数あります: {differ[sex]}")
        rest = [city[a][sex] - sum(t[a][sex] for n, t in tables.items() if n not in differ[sex]) for a in city]
        if not differ[sex]:
            if any(rest):
                raise ValueError(f"{where}: 町の年齢の表の和が全市の表と合いません")
        elif min(rest) < 0 or sum(rest) != sum(totals[n][column] for n in differ[sex]):
            raise ValueError(f"{where}: 町丁別人口と合う町の和が全市の表と合いません")
    for name, table in tables.items():
        unknown = [sex for sex in (0, 1) if name in differ[sex]]
        for age, values in table.items():
            if not unknown and values[0] + values[1] != values[2]:
                raise ValueError(f"{where}: {name} の {age}歳の男女の和が合いません")
            for sex in unknown:
                values[sex] = values[2] = None
    return city, {name: tables[name] for name, _ in towns}


# ---- 行の組み立て ----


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


def population_rows(town: tuple, as_of: date, url: str) -> list[dict]:
    city, towns = town
    entries = [(ROW_CITY, "", city)] + [(ROW_TOWN, name, values) for name, values in towns]
    return [
        _base_row(as_of, order, row_type, name)
        | {
            "household_total": str(households),
            "population_total": str(total),
            "population_male": str(male),
            "population_female": str(female),
            "source_url": url,
        }
        for order, (row_type, name, (households, male, female, total)) in enumerate(entries, 1)
    ]


def _sum(values: list[int | None]) -> int | None:
    return None if None in values else sum(values)


def age_rows(
    city: dict, towns: dict[str, dict], town: tuple, as_of: date, city_url: str, url: str
) -> list[dict]:
    """総数の行は町丁別人口の男・女・人口（town）。年齢の行は、値が None の年齢を含むと空欄にする。"""
    city_values, town_values = town
    totals = dict(town_values)
    entries = [(ROW_CITY, "", city, city_values, city_url)] + [
        (ROW_TOWN, name, table, totals[name], url) for name, table in towns.items()
    ]
    rows = []
    for order, (row_type, name, table, (_, *total_values), source) in enumerate(entries, 1):
        for group, low, high in AGE_GROUPS:
            if group == AGE_TOTAL:
                male, female, total = total_values
            else:
                ages = [a for a in table if a >= low and (high is None or a <= high)]
                male, female, total = [_sum([table[a][i] for a in ages]) for i in range(3)]
            rows.append(
                _base_row(as_of, order, row_type, name)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": "" if total is None else str(total),
                    "population_male": "" if male is None else str(male),
                    "population_female": "" if female is None else str(female),
                    "source_url": source,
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

    check_license(_get(CATALOG_PAGE).decode("utf-8"))
    page = _get(PAGE).decode("utf-8")
    town_files, age_files, city_age_files = listing(page)
    if not town_files or not age_files:
        raise RuntimeError(f"ファイルが見つかりません: {PAGE}")
    refresh_from = max(town_files).year - REFRESH_YEARS + 1
    status: dict[str, str] = {}

    def book(url: str, as_of: date) -> list[list]:
        path = cache / url.rsplit("/", 1)[-1]
        if url not in status:
            status[url] = _fetch_file(url, path, as_of.year < refresh_from)
        return read_book(path.read_bytes())

    def town(as_of: date) -> tuple:
        return parse_town(book(town_files[as_of], as_of), f"{as_of} 町丁別人口")

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []

    def record(kind: str, as_of: date, url: str, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": PAGE,
                "url": url,
                "fetched_at": fetched_at,
                "status": status[url],
                "row_count": count,
            }
        )

    # 町丁別人口のファイルには日付が無いので、内容の重複とページの先頭の数で取り違えを確かめる
    seen: dict[str, date] = {}
    top = page_totals(page)
    for as_of in _select_points(town_files):
        parsed = town(as_of)
        key = json.dumps(parsed, ensure_ascii=False)
        if key in seen:
            raise ValueError(f"{as_of}: {seen[key]} と内容が同じファイルです: {town_files[as_of]}")
        seen[key] = as_of
        if top and top[0] == as_of + timedelta(days=1) and top[1] != parsed[0]:
            raise ValueError(f"{as_of}: 合計がページの先頭の数と合いません: {parsed[0]} {top[1]}")
        rows = population_rows(parsed, as_of, town_files[as_of])
        population += rows
        record("population", as_of, town_files[as_of], len(rows))

    for as_of in _select_points(age_files):
        where = f"{as_of} 年齢別"
        if as_of not in town_files:
            raise ValueError(f"{where}: 同じ日の町丁別人口がありません")
        city, blocks = parse_age(book(age_files[as_of], as_of), as_of, where)
        city_url = age_files[as_of]
        if city is None:
            if as_of not in city_age_files:
                raise ValueError(f"{where}: 全市の年齢の表がありません")
            city_url = city_age_files[as_of]
            city = parse_city_age(book(city_url, as_of), as_of, where)
        reference = town(as_of)
        city, towns = reconcile(blocks, city, reference, where)
        for sex, label in ((0, "男"), (1, "女")):
            names = [name for name, table in towns.items() if table[0][sex] is None]
            if names:
                logger.warning(f"  {where}: 町丁別人口と合わず年齢ごとの{label}を NULL にした町: {'、'.join(names)}")
        rows = age_rows(city, towns, reference, as_of, city_url, age_files[as_of])
        by_age += rows
        record("age", as_of, age_files[as_of], len(rows))

    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows")
