"""松江市「町丁別世帯数・人口調表」「町丁別・年齢別人口集計表（５歳刻み）」のダウンロード。

松江市統計情報データベース（掲載データはクリエイティブ・コモンズ表示 2.1 日本ライセンス）から、
住民基本台帳による町丁別の人口を取り込む。

- どちらの表も月末ごとに 1 つの Excel（xls）がある。一覧は、データのページ（/data）の CSRF トークンとセッションを使って
  /data/search に POST すると 1 ページずつ返る。ファイルは一覧にある ID の /data/download/<ID> で取る。
- 町丁別世帯数・人口調表は、【総数】の行の後に町丁の行が並び、まとまりごとに【橋北計】【鹿島町計】などの計の行がある。
- 年齢別の表は町丁ごとの 1 行に、年齢階級ごとの男・女・計が横に並び、最後の行が総合計。まとまりの計の行は無い。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import calendar
import html
import http.client
import http.cookiejar
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

import xlrd

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://ntoukei2.city.matsue.shimane.jp"
LICENSE_PAGE = SITE + "/index.html"
DATA_PAGE = SITE + "/data"
SEARCH_URL = SITE + "/data/search"
DOWNLOAD_URL = SITE + "/data/download/{}"
# ライセンスのページの本文に、これらの文（NFKC・空白なしで比べる）とライセンスへのリンクが無ければ止める
LICENSE_SENTENCES = (
    "当サイトの「松江市統計情報データベース」のページに掲載された松江市の著作物",
    "クリエイティブ・コモンズ表示2.1日本ライセンス",
    "非営利、営利問わず、どなたでも自由に利用ができます",
)
LICENSE_URL = "http://creativecommons.org/licenses/by/2.1/jp/"

# 一覧の分類（人口）と、2 つの表の (統計タイトルの番号, 名前)。名前が違えば止める
GENRE_ID = 32
TOWN_TITLE = (177, "町丁別世帯数・人口調表")
AGE_TITLE = (181, "町丁別・年齢別人口集計表（５歳刻み）")

# 毎回取得し直す時点の年（最新の時点の年から数える）の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 4.0
RETRIES = 3

CITY_CODE = "32201"
CITY_NAME = "松江市"

ROW_CITY = "市"
ROW_AREA = "地域"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 100, 5)
] + [("100歳以上", 100, None)]
# 年齢別の表の見出し（NFKC・空白なし）。町名の列の後は、年齢階級と合計が 3 列（男・女・計）ずつ
_AGE_HEADER = [f"{low}~" for low in range(0, 105, 5)] + ["合計"]
_AGE_WIDTH = 1 + 3 * len(_AGE_HEADER)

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


class Client:
    """Cookie を持ち、リクエストを REQUEST_INTERVAL 秒以上空けて送る。"""

    def __init__(self) -> None:
        self._opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()), HTTPSHandler(context=_context()))
        self._next_request = 0.0
        self._token = None

    def request(self, url: str, form: dict | None = None) -> bytes:
        """失敗したら取り直す。403（アクセスの拒否）は取り直さずに止める。"""
        # Accept が無いと /data/search はエラーを返す
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if form is not None:
            headers |= {"X-CSRF-Token": self._token, "X-Requested-With": "XMLHttpRequest"}
            form = form | {"authenticity_token": self._token}
        data = None if form is None else urlencode(form).encode()
        for attempt in range(RETRIES):
            time.sleep(max(0.0, self._next_request - time.monotonic()))
            try:
                with self._opener.open(Request(url, data=data, headers=headers), timeout=300) as resp:
                    body = resp.read()
                    length = resp.headers.get("Content-Length")
                if length is not None and len(body) != int(length):
                    raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
                return body
            except (OSError, http.client.HTTPException) as error:
                if (isinstance(error, HTTPError) and error.code == 403) or attempt == RETRIES - 1:
                    raise
                logger.warning(f"  retry {url}: {error}")
            finally:
                self._next_request = time.monotonic() + REQUEST_INTERVAL
        raise AssertionError("unreachable")

    def read_token(self) -> None:
        page = self.request(DATA_PAGE).decode("utf-8")
        match = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
        if not match:
            raise RuntimeError(f"{DATA_PAGE}: CSRF トークンがありません")
        self._token = html.unescape(match[1])


def _fetch_file(client: Client, url: str, path: Path, cached: bool) -> str:
    """ファイルを path に置く。cached で path があれば取得しない。Excel でない中身（エラーページなど）は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = client.request(url)
    if not body.startswith(b"\xd0\xcf\x11\xe0"):
        raise OSError(f"{url}: Excel（xls）のファイルではありません")
    path.write_bytes(body)
    return "downloaded"


# ---- ページの読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _text(fragment: str) -> str:
    return _compact(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def check_license(page: str, url: str) -> None:
    text = _text(page)
    if any(_compact(s) not in text for s in LICENSE_SENTENCES) or f'href="{LICENSE_URL}"' not in page:
        raise RuntimeError(f"{url}: ライセンス（CC BY 2.1 JP）の表示が見つかりません")


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_listing(page: str, title: str) -> tuple[int, int, list[tuple[date, str]]]:
    """一覧の 1 ページ。(全件数, ページ数, [(時点, ファイルの ID)])。"""
    text = _text(page)
    count = re.search(r"検索結果:(\d+)件", text)
    if f"【統計タイトル】{_compact(title)}" not in text or not count:
        raise ValueError(f"{SEARCH_URL}: {title} の一覧ではありません")
    items = []
    for row in re.findall(r"<tr>.*?</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if not cells:
            continue
        name = _text(cells[1])
        match = re.fullmatch(re.escape(_compact(title)) + r"\((\d{4})年(\d{1,2})月\)", name)
        files = re.findall(r"/data/download/(\d+)", row)
        if not match or len(files) != 1:
            raise ValueError(f"{SEARCH_URL}: 想定にない行です: {name!r} {files}")
        items.append((_month_end(int(match[1]), int(match[2])), files[0]))
    pages = max([1] + [int(n) for n in re.findall(r'data-pagenum="(\d+)"', page)])
    return int(count[1]), pages, items


def listing(client: Client, title_id: int, title: str) -> dict[date, str]:
    """時点 -> ファイルの ID。一覧の全ページを読む。"""
    files: dict[date, str] = {}
    number, last, total = 1, 1, 0
    while number <= last:
        form = {"genre_id": GENRE_ID, "stats_title_id": title_id, "pagenum": number}
        total, pages, items = parse_listing(client.request(SEARCH_URL, form).decode("utf-8"), title)
        last = max(last, pages)
        for as_of, file_id in items:
            if as_of in files:
                raise ValueError(f"{title} {as_of}: ファイルが複数あります: {files[as_of]} / {file_id}")
            files[as_of] = file_id
        number += 1
    if not files or len(files) != total:
        raise ValueError(f"{title}: 一覧の件数が合いません（{len(files)} / {total}）")
    return files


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
    """中身のある唯一のシートの行。"""
    book = xlrd.open_workbook(file_contents=data, logfile=io.StringIO())
    sheets = [sheet for sheet in book.sheets() if sheet.nrows]
    if len(sheets) != 1:
        raise ValueError(f"中身のあるシートが 1 つではありません: {[s.name for s in sheets]}")
    return [sheets[0].row_values(i) for i in range(sheets[0].nrows)]


def _integer(value) -> int | None:
    """人数のセル（数値か数字の文字列）。数字でないセルは None。"""
    if isinstance(value, str):
        text = _compact(value)
        return int(text) if re.fullmatch(r"\d+", text) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != int(value) or value < 0:
        raise ValueError(f"人数が 0 以上の整数ではありません: {value!r}")
    return int(value)


def _check_date(rows: list[list], as_of: date, where: str) -> None:
    for row in rows[:3]:
        for cell in row:
            match = re.search(r"(?:(平成|令和)(元|\d+)|(\d{4}))年(\d{1,2})月(末|\d{1,2}日)現在", _compact(cell))
            if match:
                era, era_year, year, month, day = match.groups()
                if era:
                    year = {"平成": 1988, "令和": 2018}[era] + (1 if era_year == "元" else int(era_year))
                found = _month_end(int(year), int(month))
                if day != "末":
                    found = found.replace(day=int(day[:-1]))
                if found != as_of:
                    raise ValueError(f"{where}: シートの日付 {found} が時点 {as_of} と違います")
                return
    raise ValueError(f"{where}: シートの日付がありません")


def parse_town(rows: list[list], as_of: date, where: str) -> tuple[list[int], list[tuple]]:
    """町丁別世帯数・人口調表。(全市の値, [(地域, 値, [(町丁, 値)])])。値は世帯数・人口・男・女。"""
    _check_date(rows, as_of, where)
    head = next((i for i, row in enumerate(rows) if row and _compact(row[0]) == "町名"), None)
    if head is None:
        raise ValueError(f"{where}: 見出しがありません")
    labels = [_compact(c) for c in rows[head]]
    sub = [_compact(c) for c in rows[head + 1]]
    try:
        household = labels.index("世帯数")
        total = sub.index("計")
    except ValueError as error:
        raise ValueError(f"{where}: 見出しが想定と違います: {labels} {sub}") from error
    columns = [household, total, total + 1, total + 2]
    if household not in (1, 2) or total != household + 1 or sub[total : total + 3] != ["計", "男", "女"]:
        raise ValueError(f"{where}: 見出しが想定と違います: {labels} {sub}")
    width = total + 3
    city = None
    areas: list[tuple] = []
    towns: list[tuple] = []
    footer = False
    for index in range(head + 2, len(rows)):
        row = list(rows[index]) + [""] * width
        spot = f"{where} {index + 1}行目"
        name = _compact(row[0])
        note = "".join(_compact(c) for c in row[1:household])
        values = [_integer(row[c]) for c in columns]
        footer = footer or any(re.match(r"資料:|注\d", _compact(c)) for c in row)
        if all(v is None for v in values):
            if not footer and any(_compact(c) for c in row):
                raise ValueError(f"{spot}: 値が読めません: {name!r}")
            continue
        if footer or None in values or any(_compact(c) for c in row[width:]):
            raise ValueError(f"{spot}: 行が想定と違います: {name!r} {values}")
        area = re.fullmatch(r"【(.+)計】", name)
        if not name and note == "(うち日本人)" and city is not None and not areas and not towns:
            continue
        if not name or note:
            raise ValueError(f"{spot}: 行が想定と違います: {name!r} {note!r}")
        if name == "【総数】":
            if city is not None:
                raise ValueError(f"{spot}: 総数の行が複数あります")
            city = values
        elif area:
            areas.append((area[1], values, towns))
            towns = []
        elif "【" in name:
            raise ValueError(f"{spot}: 想定にない計の行です: {name!r}")
        else:
            towns.append((name, values))
    if city is None or not areas or towns:
        raise ValueError(f"{where}: 総数の行か、地域の計の行がありません")
    return city, areas


def parse_age(rows: list[list], as_of: date, where: str) -> tuple[list[int], list[tuple[str, list[int]]]]:
    """年齢別の表。(総合計の値, [(町丁, 値)])。値は年齢階級と合計の (男, 女, 計) を並べたもの。"""
    _check_date(rows, as_of, where)
    head = next((i for i, row in enumerate(rows) if row and _compact(row[0]) == "年齢町名"), None)
    if head is None:
        raise ValueError(f"{where}: 見出しがありません")
    labels = [_compact(c) for c in rows[head]]
    sub = [_compact(c).replace("合計", "計") for c in rows[head + 1]]
    if labels[1::3] != _AGE_HEADER or len(labels) != _AGE_WIDTH or sub[1:] != ["男", "女", "計"] * len(_AGE_HEADER):
        raise ValueError(f"{where}: 見出しが想定と違います: {labels} {sub}")
    city = None
    towns = []
    for index in range(head + 2, len(rows)):
        row = rows[index]
        spot = f"{where} {index + 1}行目"
        name = _compact(row[0])
        values = [_integer(c) for c in row[1:]]
        if all(v is None for v in values):
            if name:
                raise ValueError(f"{spot}: 値が読めません: {name!r}")
            continue
        if not name or None in values or city is not None:
            raise ValueError(f"{spot}: 行が想定と違います: {name!r}")
        for i in range(0, len(values), 3):
            if values[i] + values[i + 1] != values[i + 2]:
                raise ValueError(f"{spot}: {name} の男女の和が計と合いません")
        if any(sum(values[sex:-3:3]) != values[len(values) - 3 + sex] for sex in range(3)):
            raise ValueError(f"{spot}: {name} の年齢の和が合計と合いません")
        if name == "総合計":
            city = values
        else:
            towns.append((name, values))
    if city is None or not towns:
        raise ValueError(f"{where}: 総合計の行がありません")
    return city, towns


# ---- 検査と行の組み立て ----


def _total(items: list[list[int]]) -> list[int]:
    return [sum(column) for column in zip(*items)]


def _entries(tree: tuple, where: str) -> list[tuple[str, str, list[int]]]:
    """(行の区分, 名前, 値) を、全市、地域、その町丁の順に並べる。町丁の和が地域、地域の和が全市と合うことを確かめる。"""
    city, areas = tree
    entries = [(ROW_CITY, "", city)]
    for area, values, towns in areas:
        if not towns or _total([v for _, v in towns]) != values:
            raise ValueError(f"{where}: {area} の町丁の和が計の行と合いません")
        entries.append((ROW_AREA, area, values))
        entries += [(ROW_TOWN, name, v) for name, v in towns]
    if _total([values for _, values, _ in areas]) != city:
        raise ValueError(f"{where}: 地域の和が総数の行と合いません")
    keys = [(row_type, name) for row_type, name, _ in entries]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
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


def age_rows(tree: tuple, population: list[dict], as_of: date, url: str, where: str) -> list[dict]:
    """全市と町丁の年齢別の行。順番（row_order）と名前は町丁別の表に合わせ、人数が町丁別の表と一致することを確かめる。
    年齢別の表に無い町丁は、町丁別の表の人口が 0 のときだけ認め、行を作らない。"""
    city, towns = tree
    if _total([values for _, values in towns]) != city:
        raise ValueError(f"{where}: 町丁の和が総合計の行と合いません")
    values_by_name = dict(towns)
    if len(values_by_name) != len(towns):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
    unknown = set(values_by_name) - {r["street_address"] for r in population if r["row_type"] == ROW_TOWN}
    if unknown:
        raise ValueError(f"{where}: 町丁別の表に無い町丁があります: {sorted(unknown)}")
    rows = []
    for row in population:
        row_type, name = row["row_type"], row["street_address"]
        if row_type == ROW_AREA:
            continue
        values = city if row_type == ROW_CITY else values_by_name.get(name)
        if values is None:
            if row["population_total"] != "0":
                raise ValueError(f"{where}: 年齢別の表に町丁がありません: {name}")
            continue
        male, female, total = values[-3:]
        if [str(total), str(male), str(female)] != [row[key] for key in _VALUE_KEYS[1:]]:
            raise ValueError(f"{where}: {name or CITY_NAME} の人数が町丁別の表と合いません")
        groups = [(AGE_TOTAL, None, None, len(_AGE_HEADER) - 1)]
        groups += [(*band, index) for index, band in enumerate(AGE_BANDS)]
        for group, low, high, index in groups:
            male, female, total = values[3 * index : 3 * index + 3]
            rows.append(
                _base_row(as_of, row["row_order"], row_type, name)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(total),
                    "population_male": str(male),
                    "population_female": str(female),
                    "source_url": url,
                }
            )
    return rows


def parse_point(as_of: date, town: tuple[list, str], age: tuple[list, str]) -> tuple[list, list]:
    """1 つの時点の (町丁別人口の行, 年齢別の行)。引数は表ごとの (シートの行, ファイルの URL)。"""
    where = f"{as_of} {TOWN_TITLE[1]}"
    population = population_rows(parse_town(town[0], as_of, where), as_of, town[1], where)
    where = f"{as_of} {AGE_TITLE[1]}"
    return population, age_rows(parse_age(age[0], as_of, where), population, as_of, age[1], where)


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    client = Client()
    check_license(client.request(LICENSE_PAGE).decode("utf-8"), LICENSE_PAGE)
    client.read_token()
    town_files = listing(client, *TOWN_TITLE)
    age_files = listing(client, *AGE_TITLE)
    points = _select_points(town_files)
    missing = [as_of for as_of in points if as_of not in age_files]
    if missing:
        raise ValueError(f"{AGE_TITLE[1]}: 時点がありません: {missing}")
    refresh_from = points[-1].year - REFRESH_YEARS + 1

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []
    for as_of in points:
        sources = []
        statuses = []
        for kind, file_id in (("population", town_files[as_of]), ("age", age_files[as_of])):
            url = DOWNLOAD_URL.format(file_id)
            path = cache / f"{file_id}.xls"
            statuses.append(_fetch_file(client, url, path, as_of.year < refresh_from))
            sources.append((read_book(path.read_bytes()), url))
        rows, ages = parse_point(as_of, *sources)
        population += rows
        by_age += ages
        for kind, (_, url), status, count in zip(("population", "age"), sources, statuses, (len(rows), len(ages))):
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": DATA_PAGE,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": status,
                    "row_count": count,
                }
            )
        logger.info(f"  {as_of}: population {len(rows)} rows, age {len(ages)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(points)} points")
