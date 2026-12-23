"""福井市「町丁別 人口・世帯数」「町丁別 年齢別人口」のダウンロード。

福井市オープンデータパーク（クリエイティブ・コモンズ表示 2.1 日本ライセンス）の Excel を取り込む。

- 「町丁別 人口・世帯数」（chocho）: 町丁ごとの世帯数と人口。町丁の行だけで、合計の行は無い
- 「全域・地区別 人口・世帯数」（chiku）: 同じ日付の市全域と地区の合計
- 「町丁別 年齢別人口」（chochonenrei）: 町丁ごとの 5 歳階級の男女別人口。人口が少ない町丁は「×」（秘匿）

2 つのページにファイルがある。年ごとのファイルは月のシートを持ち、月ごとのファイルはシートが 1 つ。
chochonenrei201010-201610.xlsx は、各年の 10 月のシートを持つ。どのシートも 1 行目が「#LINK」で、2 行目にファイル名
（chocho202601 など）、5 行目に列名がある。

取り込む時点は、各年の 1 月 1 日に最も近い時点（183 日以内。同じ近さなら早いほう）と最新の時点（_select_points）。
型変換は dbt 側で行う。
"""

import http.client
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.fukui.lg.jp/sisei/tokei/opendata/"
PAGES = (SITE + "p018979.html", SITE + "opendatajinkou.html")
LICENSE_URL = "http://creativecommons.org/licenses/by/2.1/jp/"
LICENSE_SENTENCE = "クリエイティブ・コモンズ表示2.1日本ライセンス"

CITY_CODE = "18201"
CITY_NAME = "福井市"
CITY_LABEL = "福井市全域"

REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

ROW_CITY = "市"
ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"

TOWN = "chocho"
DISTRICT = "chiku"
AGE = "chochonenrei"

# 町丁・地区の列は、2012 年 8 月から「混合世帯」が増える
_HEAD = ("#property", "地区名称", "日本(男)", "日本(女)", "日本人", "外国(男)", "外国(女)", "外国人", "日本世帯", "外国世帯")
_TAIL = ("男", "女", "合計", "世帯")
POPULATION_HEADS = (_HEAD + _TAIL, _HEAD + ("混合世帯",) + _TAIL)

# 年齢の階級: 0～4歳から 95～99歳、100歳以上
AGE_LAYOUT: list[tuple[str, int, int | None]] = [
    (f"{age}～{age + 4}歳", age, age + 4) for age in range(0, 100, 5)
] + [("100歳以上", 100, None)]
AGE_TOTAL = "総数"
# 原典の 3 区分（階級の位置の範囲）。5 歳階級の和と合うことを確かめる
_BROAD = ((0, 3), (3, 13), (13, 21))
_BROAD_LABELS = ("0-14歳", "15-64歳", "65-歳")
_FIVE_LABELS = tuple(f"{age}-{age + 4}歳" for age in range(0, 100, 5)) + ("100-歳",)
AGE_HEAD = ("#property", "地区名称") + tuple(
    f"{label}({sex})" for sex in ("計", "男", "女") for label in _FIVE_LABELS + _BROAD_LABELS
)
_AGE_CELLS = len(AGE_HEAD) - 2
# 2026 年 2 月からの月ごとのファイルは、男の 5～9歳の列名が「0-4歳(男)」になっている（値は、男 + 女 = 計 で 5～9歳と確かめられる）
AGE_HEADS = (AGE_HEAD, AGE_HEAD[:27] + (AGE_HEAD[26],) + AGE_HEAD[28:])

SUPPRESSED = "×"

# 町丁の名前の外字（私用領域の文字）-> 文字。同じ町丁を外字なしで載せている時点のファイル（町丁別 人口・世帯数の
# 2014 年から 2019 年 2 月と、2026 年 2 月から）の名前に合わせる
GAIJI = {
    "\ue06b": "甑",
    "\ue529": "奥",
    "\ue536": "久",
    "\ue53d": "公",
    "\ue544": "漆",
    "\ue54b": "松",
    "\ue55c": "燈",
    "\ue55e": "栃",
    "\ue560": "八",
    "\ue561": "発",
    "\ue569": "縫",
    "\ue579": "鷲",
    "\ueb80": "楢",
}
# 外字があるファイルの時点（両端を含む）。この範囲の時点に外字が無いとき、範囲の外の時点にあるときは止まる
GAIJI_PERIODS: dict[str, list[tuple[date, date]]] = {
    TOWN: [(date(2010, 1, 1), date(2013, 12, 1)), (date(2019, 3, 1), date(2026, 1, 1))],
    AGE: [(date(2010, 10, 1), date(2026, 1, 1))],
}

# 町丁別 人口・世帯数のシートが、別の月の内容になっている時点 -> 同じ内容の月。この時点は取り込まない。
# 2 つのシートが同じでなくなったとき（原典が直ったとき）は止まる
COPIED_SHEETS: dict[date, date] = {date(2018, 1, 1): date(2018, 2, 1)}

# 年齢別人口の空欄を 0 と読む時点。ほかの時点の空欄はエラー。空欄が無くなったときは止まる
AGE_BLANK_AS_ZERO: set[date] = {date(2026, 1, 1)}

# 年齢別人口の町丁の人口が、同じ日付の町丁別 人口・世帯数と違う時点 -> 町丁 -> 差（年齢別 - 町丁別）の計・男・女。
# 原典のまま取り込む。この時点を取得して差が表と違えば止まる
AGE_POPULATION_DIFFERENCES: dict[date, dict[str, tuple[int, int, int]]] = {
    date(2026, 12, 1): {
        "足羽1丁目": (1, 0, 1),
        "江端町": (2, 1, 1),
        "大宮6丁目": (1, 1, 0),
        "加茂河原2丁目": (1, 1, 0),
        "花月5丁目": (1, 1, 0),
        "北四ツ居町": (2, 2, 0),
        "黒丸町": (1, 1, 0),
        "光陽1丁目": (1, 1, 0),
        "光陽3丁目": (3, 1, 2),
        "志比口2丁目": (1, 0, 1),
        "高木北2丁目": (2, 0, 2),
        "二の宮2丁目": (1, 1, 0),
        "西開発4丁目": (1, 1, 0),
        "新田塚2丁目": (1, 1, 0),
        "福新町": (2, 0, 2),
        "文京5丁目": (4, 3, 1),
        "渕1丁目": (1, 0, 1),
        "町屋3丁目": (1, 1, 0),
        "南四ツ居2丁目": (2, 1, 1),
        "四ツ井1丁目": (1, 0, 1),
        "四ツ井2丁目": (2, 1, 1),
        "和田中1丁目": (1, 0, 1),
        "和田東1丁目": (2, 2, 0),
        "西二ツ屋町": (1, 1, 0),
        "石盛町": (4, 2, 2),
        "上野本町4丁目": (1, 1, 0),
        "定正町": (1, 1, 0),
        "東森田4丁目": (1, 1, 0),
        "小路町": (1, 1, 0),
        "天王町": (1, 1, 0),
        "南西俣町": (1, 0, 1),
        "大森町": (1, 0, 1),
    },
}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"

_VARIATION_SELECTORS = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]")


class Sheet(NamedTuple):
    """1 つの時点のシート。name が None のファイルは、シートが 1 つ。"""

    url: str
    page: str
    name: str | None


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_last_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。1 件ずつ、REQUEST_INTERVAL 秒以上空けて取得し、Content-Length より短ければ失敗にする。"""
    global _last_request
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _last_request + REQUEST_INTERVAL - time.monotonic()))
        try:
            with urlopen(
                Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()
            ) as resp:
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
        finally:
            _last_request = time.monotonic()
    raise AssertionError("unreachable")


def _download(cache: Path, url: str, refresh: bool) -> tuple[Path, str]:
    """ファイルをキャッシュに置く。xlsx（zip）でなければ失敗にする。"""
    path = cache / url.rsplit("/", 1)[1]
    if path.exists() and not refresh:
        return path, "cached"
    body = _get(url)
    if not body.startswith(b"PK"):
        raise RuntimeError(f"{url}: xlsx ではありません")
    path.write_bytes(body)
    return path, "downloaded"


def _check_license(html: str, page: str) -> None:
    """ページに、オープンデータを CC BY 2.1 日本で提供するという表示があること。"""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", unescape(re.sub(r"<[^>]+>", "", html))))
    if LICENSE_SENTENCE not in text or f'href="{LICENSE_URL}"' not in html:
        raise RuntimeError(f"{page}: クリエイティブ・コモンズ表示 2.1 日本の表示が見つかりません")


def listing(pages: dict[str, str]) -> dict[str, dict[date, Sheet]]:
    """ページの HTML から、種類（chocho・chiku・chochonenrei）ごとの 時点 -> シート。同じ時点が 2 つあれば止まる。"""
    result: dict[str, dict[date, Sheet]] = {TOWN: {}, DISTRICT: {}, AGE: {}}
    for page, html in pages.items():
        for href in sorted(set(re.findall(r'href="([^"]+\.xlsx)"', html))):
            stem = href.rsplit("/", 1)[1].removesuffix(".xlsx")
            match = re.fullmatch(r"(chochonenrei|chocho|chiku)(\d{4}|\d{6}|\d{6}-\d{6})", stem)
            if not match:
                continue
            kind, period = match.groups()
            url = urljoin(page, href)
            if len(period) == 6:
                points = {date(int(period[:4]), int(period[4:]), 1): None}
            elif len(period) == 4:
                points = {date(int(period), month, 1): f"{month}月" for month in range(1, 13)}
            else:
                first, last = period.split("-")
                if first[4:] != last[4:]:
                    raise RuntimeError(f"{url}: ファイル名の期間が読めません")
                month = int(first[4:])
                points = {
                    date(year, month, 1): f"{year}.{month:02d}"
                    for year in range(int(first[:4]), int(last[:4]) + 1)
                }
            for as_of, name in points.items():
                if as_of in result[kind]:
                    raise RuntimeError(f"{kind} {as_of}: ファイルが 2 つあります: {result[kind][as_of].url} {url}")
                result[kind][as_of] = Sheet(url, page, name)
    missing = [kind for kind, points in result.items() if not points]
    if missing:
        raise RuntimeError(f"ファイルのリンクが見つかりません: {missing}")
    return result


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


# ---- シートの読み取り ----


def read_sheets(data: bytes) -> dict[str, list[list]]:
    """すべてのシートの行（シート名の前後の空白は除く）。"""
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return {ws.title.strip(): [list(row) for row in ws.iter_rows(values_only=True)] for ws in book.worksheets}
    finally:
        book.close()


def sheet_body(sheets: dict[str, list[list]], sheet: str | None, kind: str, as_of: date) -> tuple[list, list[list]]:
    """時点のシートの列名と、値のある行。ファイル名の行で、種類と時点を確かめる。"""
    where = f"{kind} {as_of}"
    if sheet is None:
        if len(sheets) != 1:
            raise ValueError(f"{where}: シートが 1 つではありません: {list(sheets)}")
        rows = next(iter(sheets.values()))
    else:
        rows = sheets[sheet]
    expected = f"{kind}{as_of:%Y%m}"
    if len(rows) < 8 or rows[0][0] != "#LINK" or rows[1][1] != expected:
        raise ValueError(f"{where}: ファイル名の行が {expected} ではありません: {rows[1][:2] if len(rows) > 1 else rows}")
    head = rows[4]
    while head and head[-1] is None:
        head = head[:-1]
    body = [row[: len(head)] for row in rows[7:] if any(cell not in (None, "") for cell in row)]
    if any(cell not in (None, "") for row in rows[7:] for cell in row[len(head):]):
        raise ValueError(f"{where}: 列名の無い列に値があります")
    numbers = [row[0] for row in body]
    if not all(isinstance(n, int) for n in numbers) or any(a >= b for a, b in zip(numbers, numbers[1:])):
        raise ValueError(f"{where}: 行の番号が順に並んでいません")
    return head, body


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）と異体字セレクタを除く。"""
    text = unicodedata.normalize("NFKC", "" if value is None else str(value))
    return _VARIATION_SELECTORS.sub("", re.sub(r"\s+", "", text))


def names_of(values: list, kind: str, as_of: date) -> list[str]:
    """名前の列。外字は GAIJI の文字にする。表に無い外字や制御文字があれば止まる。"""
    where = f"{kind} {as_of}"
    found: set[str] = set()
    names = []
    for value in values:
        name = _compact(value)
        for ch in name:
            category = unicodedata.category(ch)
            if category == "Co" and ch in GAIJI:
                found.add(ch)
            elif category in ("Co", "Cn", "Cc", "Cf"):
                raise ValueError(f"{where}: 名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
        if not name:
            raise ValueError(f"{where}: 名前が空です")
        names.append(name.translate(str.maketrans(GAIJI)))
    in_period = any(a <= as_of <= b for a, b in GAIJI_PERIODS.get(kind, []))
    if bool(found) != in_period:
        raise ValueError(f"{where}: 外字の有無が表と違います（{sorted(map(hex, map(ord, found)))}）")
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: 名前が重複しています: {sorted(n for n in set(names) if names.count(n) > 1)}")
    return names


def _integer(value, where: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = _compact(value)
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"{where}: 整数として読めないセルです: {value!r}")
    return int(text)


def _population_values(head: list, row: list, where: str) -> tuple[int, int, int, int]:
    """世帯数・人口・男・女。"""
    cells = dict(zip(head, row))
    household, total, male, female = (_integer(cells[k], where) for k in ("世帯", "合計", "男", "女"))
    if male + female != total:
        raise ValueError(f"{where}: 男 + 女が合計と違います: {male} + {female} != {total}")
    return household, total, male, female


def parse_population(as_of: date, town_sheet: tuple, district_sheet: tuple) -> list[dict]:
    """1 時点の市・地区・町丁の行（row_order の順）。町丁の和と地区の和は、それぞれ市の行と一致すること。"""
    rows = []
    for kind, (head, body) in ((DISTRICT, district_sheet), (TOWN, town_sheet)):
        if tuple(head) not in POPULATION_HEADS:
            raise ValueError(f"{kind} {as_of}: 列名が想定と違います: {head}")
        names = names_of([row[1] for row in body], kind, as_of)
        if kind == DISTRICT and names[0] != CITY_LABEL:
            raise ValueError(f"{kind} {as_of}: 最初の行が {CITY_LABEL} ではありません: {names[0]}")
        if kind == TOWN and CITY_LABEL in names:
            raise ValueError(f"{kind} {as_of}: 町丁別の表に市全域の行があります")
        for index, (name, row) in enumerate(zip(names, body)):
            if kind == TOWN:
                row_type = ROW_TOWN
            else:
                row_type = ROW_CITY if index == 0 else ROW_DISTRICT
            values = _population_values(head, row, f"{kind} {as_of} {name}")
            rows.append((row_type, "" if row_type == ROW_CITY else name, values))
    city = rows[0][2]
    for row_type in (ROW_DISTRICT, ROW_TOWN):
        sums = tuple(map(sum, zip(*(values for t, _, values in rows if t == row_type))))
        if sums != city:
            raise ValueError(f"{as_of}: {row_type}の和 {sums} が市の行 {city} と違います（世帯数・人口・男・女）")
    return [
        {
            "year": str(as_of.year),
            "as_of_date": as_of.isoformat(),
            "row_order": order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": row_type,
            "street_address": name,
            "household_total": str(household),
            "population_total": str(total),
            "population_male": str(male),
            "population_female": str(female),
        }
        for order, (row_type, name, (household, total, male, female)) in enumerate(rows, 1)
    ]


def parse_age(as_of: date, age_sheet: tuple, population: list[dict], compare: bool = True) -> list[dict]:
    """1 時点の町丁の、総数と年齢階級の行。population は同じ日付の parse_population の行で、町丁の名前の並びが
    同じであること。秘匿していない町丁の総数・男・女が、同じ町丁の人口と一致すること（AGE_POPULATION_DIFFERENCES を除く）。
    compare が False のとき（COPIED_SHEETS の時点）は、population は町丁の名前と並びだけに使う。"""
    head, body = age_sheet
    where = f"{AGE} {as_of}"
    if tuple(head) not in AGE_HEADS:
        raise ValueError(f"{where}: 列名が想定と違います: {head}")
    names = names_of([row[1] for row in body], AGE, as_of)
    towns = [r for r in population if r["row_type"] == ROW_TOWN]
    if names != [r["street_address"] for r in towns]:
        other = [r["street_address"] for r in towns]
        raise ValueError(f"{where}: 町丁が町丁別の表と違います: {sorted(set(names) ^ set(other))[:10]}")
    width = _AGE_CELLS // 3
    blanks = 0
    differences: dict[str, tuple[int, int, int]] = {}
    rows = []
    for name, row, town in zip(names, body, towns):
        spot = f"{where} {name}"
        cells = row[2:] + [None] * (_AGE_CELLS - len(row[2:]))
        suppressed = [_compact(c) == SUPPRESSED for c in cells]
        if all(suppressed):
            groups = [(label, low, high, ("", "", "")) for label, low, high in [(AGE_TOTAL, None, None), *AGE_LAYOUT]]
        else:
            values = []
            for cell in cells:
                if cell in (None, "") and as_of in AGE_BLANK_AS_ZERO:
                    blanks += 1
                    values.append(0)
                else:
                    values.append(_integer(cell, spot))
            total, male, female = (values[i * width : (i + 1) * width] for i in range(3))
            if any(m + f != t for t, m, f in zip(total, male, female)):
                raise ValueError(f"{spot}: 男 + 女が計と違います")
            for sex in (total, male, female):
                if [sum(sex[a:b]) for a, b in _BROAD] != sex[len(AGE_LAYOUT) :]:
                    raise ValueError(f"{spot}: 5 歳階級の和が 3 区分と違います")
            ages = list(zip(*(sex[: len(AGE_LAYOUT)] for sex in (total, male, female))))
            sums = tuple(map(sum, zip(*ages)))
            expected = tuple(int(town[k]) for k in ("population_total", "population_male", "population_female"))
            if compare and sums != expected:
                differences[name] = tuple(a - b for a, b in zip(sums, expected))
            groups = [(AGE_TOTAL, None, None, sums)]
            groups += [(label, low, high, age) for (label, low, high), age in zip(AGE_LAYOUT, ages)]
        for label, low, high, (t, m, f) in groups:
            rows.append(
                {
                    **{k: town[k] for k in ("year", "as_of_date", "row_order", "city_code", "city_and_county", "row_type", "street_address")},
                    "age_group": label,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(t),
                    "population_male": str(m),
                    "population_female": str(f),
                }
            )
    if differences != AGE_POPULATION_DIFFERENCES.get(as_of, {}):
        raise ValueError(f"{where}: 町丁別の表との差が表と違います: {differences}")
    if as_of in AGE_BLANK_AS_ZERO and not blanks:
        raise ValueError(f"{where}: 空欄がありません（AGE_BLANK_AS_ZERO から外します）")
    return rows


def check_within_city(rows: list[dict], district_sheet: tuple) -> None:
    """町丁の人口の和が、同じ日付の市全域の人口以下であること（秘匿した町丁の分だけ小さい）。"""
    head, body = district_sheet
    city = dict(zip(head, body[0]))
    for key, column in (("population_total", "合計"), ("population_male", "男"), ("population_female", "女")):
        towns = sum(int(r[key]) for r in rows if r["age_group"] == AGE_TOTAL and r[key])
        if towns > city[column]:
            raise ValueError(f"{rows[0]['as_of_date']}: 年齢別人口の町丁の和 {towns} が市の人口 {city[column]} より大きいです")


# ---- 取得と出力 ----


def _reference(as_of: date, population: list[dict]) -> list[dict]:
    """別の月の町丁別の行を、町丁の名前と並びの参照にする。"""
    return [{**row, "year": str(as_of.year), "as_of_date": as_of.isoformat()} for row in population]


def _write(out, rows: list[dict]) -> None:
    for row in rows:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は
    source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    pages = {}
    for page in PAGES:
        pages[page] = _get(page).decode("utf-8")
        _check_license(pages[page], page)
    sheets = listing(pages)

    population_points = _select_points(set(sheets[TOWN]) - set(COPIED_SHEETS))
    age_points = _select_points(sheets[AGE])
    refresh_from = max(population_points[-1], age_points[-1]).year - REFRESH_YEARS + 1
    books: dict[str, tuple[dict, str]] = {}

    def body(kind: str, as_of: date) -> tuple[list, list[list]]:
        if as_of not in sheets[kind]:
            raise RuntimeError(f"{kind} {as_of}: ファイルがありません")
        sheet = sheets[kind][as_of]
        if sheet.url not in books:
            path, status = _download(cache, sheet.url, as_of.year >= refresh_from)
            books[sheet.url] = (read_sheets(path.read_bytes()), status)
        return sheet_body(books[sheet.url][0], sheet.name, kind, as_of)

    for copied, origin in COPIED_SHEETS.items():
        if [row[1:] for row in body(TOWN, copied)[1]] != [row[1:] for row in body(TOWN, origin)[1]]:
            raise RuntimeError(f"{copied}: {origin} と同じ内容ではなくなりました（COPIED_SHEETS から外します）")

    fetched_at = datetime.now(UTC).isoformat()
    entries: list[dict] = []
    populations: dict[date, list[dict]] = {}

    def population(as_of: date) -> list[dict]:
        if as_of not in populations:
            rows = parse_population(as_of, body(TOWN, as_of), body(DISTRICT, as_of))
            for row in rows:
                kind = TOWN if row["row_type"] == ROW_TOWN else DISTRICT
                row["source_url"] = sheets[kind][as_of].url
            populations[as_of] = rows
        return populations[as_of]

    def record(kind: str, as_of: date, row_count: int) -> None:
        sheet = sheets[kind][as_of]
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": sheet.page,
                "url": sheet.url,
                "fetched_at": fetched_at,
                "status": books[sheet.url][1],
                "row_count": str(row_count),
            }
        )

    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out:
        for as_of in population_points:
            rows = population(as_of)
            _write(out, rows)
            for kind in (TOWN, DISTRICT):
                record(kind, as_of, sum(1 for r in rows if r["source_url"] == sheets[kind][as_of].url))
            logger.info(f"  {as_of}: population {len(rows)} rows")
    with (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as out:
        for as_of in age_points:
            if as_of in COPIED_SHEETS:
                rows = parse_age(as_of, body(AGE, as_of), _reference(as_of, population(COPIED_SHEETS[as_of])), compare=False)
                check_within_city(rows, body(DISTRICT, as_of))
            else:
                rows = parse_age(as_of, body(AGE, as_of), population(as_of))
            for row in rows:
                row["source_url"] = sheets[AGE][as_of].url
            _write(out, rows)
            record(AGE, as_of, len(rows))
            logger.info(f"  {as_of}: age {len(rows)} rows")
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(f"  town_population: {len(population_points)} points ({population_points[0]} - {population_points[-1]})")
    logger.info(f"  town_population_by_age: {len(age_points)} points ({age_points[0]} - {age_points[-1]})")
