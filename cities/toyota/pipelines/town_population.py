"""豊田市「町丁字別人口・世帯数」「町丁字別年齢別人口（各歳）」のダウンロード。

豊田市の統計ページ「人口　詳細データ」（クリエイティブ・コモンズ表示 4.0 国際ライセンス）から、
住民基本台帳による町丁字別の人口を取り込む。

- 月ごと（各月 1 日現在。2013 年 6 月から）のページに、Excel のファイルが並ぶ。使うのは次の 2 種類。
  - 「町丁字別人口・世帯数」（m355）: 全市、地区、町、丁目・字の行。2025 年 12 月以前の版は、シートがページごとに左右 2 段で、
    左の段を上から、続けて右の段を上から読む（1 ページ 70 行）。町は、合計の行の後に、丁目・字の行が並ぶ。
    最新の版は、丁目・字（町字コード付き）の行だけが並び、地区と全市の合計は右の表にある。
  - 「町丁字別年齢別人口（各歳）」（s105）: 地区ごとの Excel（s105_<地区>）に、町丁字ごとに男・女・計の 3 行（0〜119 歳と 120 歳以上の列）。
    最新の版は、全地区を 1 つの Excel にして、地区ごとのシートに、町丁字 × 年齢の行を縦に並べる。
- どの時点も、町丁字（町字コードの 6 桁）を 1 行ずつ持つ。人口が 0 の町丁字の行もある。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
最新の時点のファイルに、直せない原典の誤り（読み取りか値の照合の失敗）があるときは、ひとつ前の時点を最新にする。
時点の一覧は、一覧のページのリンクの文字から作り、取り込む時点のページは、本文の日付と CC BY 4.0 の表示を確かめる。
"""

import http.client
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.toyota.aichi.jp/"
LIST_PAGE = SITE + "shisei/tokei/1073355/1004630/index.html"
TERMS_PAGE = SITE + "shisei/tokei/1018965/1019046.html"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"

# 取り込むのは商用利用と再配布が許諾された CC BY のファイルだけ。ページの本文に、この文（NFKC・空白なしで比べる）が無ければ止める
LICENSE_SENTENCE = "この作品はクリエイティブ・コモンズ表示4.0国際ライセンスの下に提供されています。"

# 毎回取得し直す、時点の年（直近の年から数える）の数
REFRESH_YEARS = 2

# 同時に取得する数と、リクエストを始める間隔（秒）、取得の再試行の回数
WORKERS = 3
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "23211"
CITY_NAME = "豊田市"

# 地区の名前（全市の下の区分。豊田市の合併前の市町村の区域）。原典に別の「地区」があれば止まる
DISTRICTS = (
    "挙母地区",
    "高橋地区",
    "上郷地区",
    "高岡地区",
    "猿投地区",
    "松平地区",
    "藤岡地区",
    "小原地区",
    "足助地区",
    "下山地区",
    "旭地区",
    "稲武地区",
)
# 年齢別人口の地区ごとのファイルの名前（s105_<名前>）
AGE_FILE_KEYS = (
    "koromo",
    "takahasi",
    "kamigou",
    "takaoka",
    "sanage",
    "matudaira",
    "fujioka",
    "obara",
    "asuke",
    "shimoyama",
    "asahi",
    "inabu",
)

ROW_CITY, ROW_DISTRICT, ROW_TOWN = "市", "地区", "町"
ROW_CHOME, ROW_AZA, ROW_TOWN_ONLY = "丁目", "字", "町名のみ"
AGE_TOTAL = "総数"
# 町名だけの行（町字コードの下 3 桁が 000。丁目にも字にも入らない人口）で、町に別の丁目・字の行があるときの名前の後ろにつける文字
TOWN_ONLY_SUFFIX = "(町名のみ)"

# 町丁字別人口・世帯数（旧版）の 1 ページの行数
PAGE_ROWS = 70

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

_SEXES = ("total", "male", "female")

_FIELDS = (
    "household_total",
    "population_total",
    "population_male",
    "population_female",
)

# 原典の年齢の列: 0〜119 歳と 120 歳以上
_AGE_COLUMNS = [f"{age}歳" for age in range(120)] + ["120歳以上"]
# 年齢の行: (age_group, age_from, age_to)。0〜99 歳は 1 歳ごと、100 歳以上は上限なし
_AGE_LAYOUT = [(f"{age}歳", age, age) for age in range(100)] + [
    ("100歳以上", 100, None)
]

# 原典の町丁字の名前にある外字（私用領域の文字） -> 直した字。同じ町丁字を「柵」「畈」と書いたファイルがある。
# どの時点にも当てる。ここに無い外字があれば止まる
PRIVATE_USE_CHARS = {"\ue6cd": "柵", "\ue6d5": "畈"}
# 世帯数・人口の値が入れ替わることがある町丁字の組（地区, 名前, 名前）。人口・男・女が年齢別人口とたすき掛けで一致し、
# そのままでは一致しないときだけ、世帯数も含めて入れ替える（年齢別人口に世帯数は無いので、世帯数は照合できない）。
# どちらにも一致しなければ止まる
POPULATION_VALUE_SWAPS: list[tuple[str, str, str]] = [
    ("旭地区", "榊野町堂ノ下", "榊野町鳥居前"),
]
# 年齢別人口の地区のファイルで、同じ地区のブロックが 2 回ある時点 -> 地区。後ろのブロックは別の時点の古い値で、先頭のブロックだけを読む
# （先頭のブロックが同じ時点の人口の表と一致することは検査する）。原典が直ったとき、またはほかのファイルに重複があるときは止まる
AGE_DUPLICATE_BLOCKS: dict[date, set[str]] = {
    date(2026, 1, 1): {"松平地区"},
}
# 年齢別人口の町丁字の名前の誤り（地区, 名前） -> 人口の表の名前。年齢別人口が誤りの名前で、人口の表がこの名前のときだけ直す
AGE_NAME_CORRECTIONS: dict[tuple[str, str], str] = {
    ("小原地区", "永太郎町椰下"): "永太郎町梛下",
}

_CHOME = re.compile(r"^.+\d+丁目$")
_DATE_LABEL = re.compile(r"(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日現")
_ERA_START = {"令和": 2018, "平成": 1988}

_rate_lock = threading.Lock()
_next_request = 0.0


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _wait_turn() -> None:
    """リクエストを始める間隔を、スレッドをまたいで REQUEST_INTERVAL 秒以上にする。"""
    global _next_request
    with _rate_lock:
        now = time.monotonic()
        start = max(now, _next_request)
        _next_request = start + REQUEST_INTERVAL
    if start > now:
        time.sleep(start - now)


def _get(url: str) -> bytes:
    """URL の中身。Content-Length より短ければ失敗にする。"""
    _wait_turn()
    with urlopen(
        Request(url, headers={"User-Agent": USER_AGENT}),
        timeout=300,
        context=_context(),
    ) as resp:
        body = resp.read()
        length = resp.headers.get("Content-Length")
    if length is not None and len(body) != int(length):
        raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
    return body


def _text(url: str) -> str:
    return _get(url).decode("utf-8")


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(
        r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value))
    )


def _int(value) -> int | None:
    """数値のセルを整数にする。空欄は None、「-」は 0（原典が 0 を「-」と書く）。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return int(value)
    text = _compact(value).replace(",", "")
    if text == "":
        return None
    if text == "-":
        return 0
    if not re.fullmatch(r"\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return int(float(text))


def _required(value, where: str) -> int:
    number = _int(value)
    if number is None:
        raise ValueError(f"{where}: 値が空欄です")
    return number


class NoFallbackError(ValueError):
    """ひとつ前の時点に下げずに止める誤り（対応表に無い字、入れ替わりの組の値がどちらにも一致しない）。"""


def _town_name(value) -> str:
    """町丁字の名前。空白を除き、数字を半角にそろえ（NFKC）、外字を PRIVATE_USE_CHARS の字にする。
    「ヶ」と「ケ」などは原典のまま。表に無い外字や制御文字があれば止める。"""
    name = "".join(PRIVATE_USE_CHARS.get(ch, ch) for ch in _compact(value))
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise NoFallbackError(
                f"町丁字の名前に読めない文字があります: {name!r} U+{ord(ch):04X}"
            )
    return name


def _label_date(value, where: str) -> date:
    """シートの「令和８年１２月１日現在」の日付。"""
    match = _DATE_LABEL.search(_compact(value))
    if not match:
        raise ValueError(f"{where}: 日付として読めません: {value!r}")
    era, number, month, day = match.groups()
    year = _ERA_START[era] + (1 if number == "元" else int(number))
    return date(year, int(month), int(day))


# ---- Excel ----


def _sheets(data: bytes) -> dict[str, list[list]]:
    """Excel（.xls・.xlsx）のシート名 -> 行。"""
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_filelike(BytesIO(data))
    return {name: book.get_sheet_by_name(name).to_python() for name in book.sheet_names}


def _first_sheet(data: bytes) -> list[list]:
    sheets = _sheets(data)
    if len(sheets) != 1:
        raise ValueError(f"シートが 1 つではありません: {list(sheets)}")
    return next(iter(sheets.values()))


# ---- ページをたどって時点とファイルの URL を集める ----


def _body(html: str) -> str:
    """ページのテキスト（ライセンスの文を探す範囲）。"""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.DOTALL)
    return unicodedata.normalize(
        "NFKC", re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", text)).replace("&nbsp;", "")
    )


def _check_page(page_url: str, html: str) -> None:
    """ページに CC BY 4.0 の文と、そのライセンスのリンク、利用規約のリンクがあること。"""
    if unicodedata.normalize("NFKC", LICENSE_SENTENCE) not in _body(html):
        raise RuntimeError(f"{page_url}: {LICENSE_SENTENCE} の文がありません")
    links = [urljoin(page_url, href) for href in re.findall(r'href="([^"]+)"', html)]
    if not any(link.startswith(LICENSE_URL) for link in links):
        raise RuntimeError(f"{page_url}: {LICENSE_URL} へのリンクがありません")
    if TERMS_PAGE not in links:
        raise RuntimeError(f"{page_url}: 利用規約（{TERMS_PAGE}）へのリンクがありません")


def _check_page_date(page_url: str, html: str, as_of: date) -> None:
    """ページの本文の「2026年12月1日現在人口」が、一覧のリンクの日付と同じこと。"""
    found = {
        date(int(y), int(m), int(d))
        for y, m, d in re.findall(
            r"(\d{4})年(\d{1,2})月(\d{1,2})日現在人口", _body(html)
        )
    }
    if as_of not in found:
        raise RuntimeError(f"{page_url}: 本文に {as_of} 現在人口がありません: {found}")


def month_pages() -> dict[date, str]:
    """一覧のページのリンク「豊田市の人口　2026年12月1日現在人口　詳細データ」を、時点 -> ページの URL で返す。"""
    html = _text(LIST_PAGE)
    found: dict[date, str] = {}
    for href, label in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        match = re.fullmatch(
            r"豊田市の人口(\d{4})年(\d{1,2})月(\d{1,2})日現在人口詳細データ",
            _compact(re.sub(r"<[^>]+>", "", label)),
        )
        if not match:
            continue
        as_of = date(*map(int, match.groups()))
        url = urljoin(LIST_PAGE, href)
        if as_of in found and found[as_of] != url:
            raise RuntimeError(f"{LIST_PAGE}: {as_of} のリンクが複数あります")
        found[as_of] = url
    return found


def _page_files(page_url: str, html: str) -> tuple[str, list[str]]:
    """ページの、町丁字別人口・世帯数（m355）の URL と、年齢別人口（s105）の URL（地区ごとの 12 ファイル、または全地区の 1 ファイル）。"""
    population, by_key, combined = [], {}, []
    for href in re.findall(r'href="([^"]*/_res/[^"]+\.(?:xlsx|xls))"', html):
        url = urljoin(page_url, href)
        name = url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if name == "m355":
            population.append(url)
        elif name == "s105":
            combined.append(url)
        elif name.startswith("s105_") and name[5:] in AGE_FILE_KEYS:
            by_key.setdefault(name[5:], []).append(url)
    if len(population) != 1:
        raise RuntimeError(f"{page_url}: 町丁字別人口・世帯数のファイルが {len(population)} 個あります")
    if set(by_key) == set(AGE_FILE_KEYS) and all(len(v) == 1 for v in by_key.values()):
        return population[0], [by_key[key][0] for key in AGE_FILE_KEYS]
    if len(combined) == 1:
        return population[0], combined
    raise RuntimeError(
        f"{page_url}: 年齢別人口のファイルが読めません: 地区別 {sorted(by_key)} / 全地区 {len(combined)} 個"
    )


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


# ---- 町丁字別人口・世帯数 ----


def _entry(name_cell, cells, where: str) -> dict:
    """行の名前と値（人口・男・女・世帯数の順のセル）。"""
    total, male, female, households = (_required(c, where) for c in cells)
    return {
        "name": _town_name(name_cell),
        "values": {
            "household_total": households,
            "population_total": total,
            "population_male": male,
            "population_female": female,
        },
        "where": where,
    }


def _sum(items: list[dict]) -> dict[str, int]:
    return {key: sum(item["values"][key] for item in items) for key in _FIELDS}


def _population_old(rows: list[list], where: str) -> tuple[dict, list[dict]]:
    """旧版のシートの、全市の行と、地区ごとの町（合計の行と丁目・字の行）。
    ページ（PAGE_ROWS 行）ごとに、左の段を上から、続けて右の段を上から読む。空の行で町が終わる。
    ページの先頭の行は、直前の町の続きでもよい（町がページをまたぐ）。"""
    head = [
        [_compact(c) for c in row[:10]]
        for row in rows[:2]
    ]
    if head[0][0] != "町・丁字名" or head[0][5] != "町・丁字名":
        raise ValueError(f"{where}: 見出しの「町・丁字名」がありません: {head[0]!r}")
    start = 1
    while _compact(rows[start][5]) == "" and start < 3:
        start += 1
    header = [" ".join(row[k] for row in head[:start]) for k in range(10)]
    for offset in (0, 5):
        labels = header[offset : offset + 5]
        if not (
            labels[1].endswith("人口") or "総数" in labels[1]
        ) or "男" not in labels[2] or "女" not in labels[3] or "世帯数" not in labels[4]:
            raise ValueError(f"{where}: 見出しが想定と違います: {labels!r}")
    city = None
    districts: list[dict] = []
    group: dict | None = None
    for page in range(start, len(rows), PAGE_ROWS):
        for offset in (0, 5):
            for index in range(page, min(page + PAGE_ROWS, len(rows))):
                row = rows[index]
                cells = [row[offset + k] if offset + k < len(row) else "" for k in range(5)]
                if all(_compact(c) == "" for c in cells):
                    group = None
                    continue
                spot = f"{where} {index + 1}行目{offset + 1}列目"
                entry = _entry(cells[0], cells[1:], spot)
                name = entry["name"]
                if name == "全市":
                    if city is not None or districts:
                        raise ValueError(f"{spot}: 全市の行が先頭ではありません")
                    city, group = entry, None
                    continue
                if city is None:
                    raise ValueError(f"{spot}: 先頭の行が全市ではありません: {name}")
                if name.endswith("地区"):
                    if name not in DISTRICTS:
                        raise ValueError(f"{spot}: 想定にない地区です: {name}")
                    if any(d["name"] == name for d in districts):
                        raise ValueError(f"{spot}: 地区が重複しています: {name}")
                    districts.append({"name": name, "entry": entry, "towns": []})
                    group = None
                    continue
                if not districts:
                    raise ValueError(f"{spot}: 地区の前に町の行があります: {name}")
                if group is not None and name.startswith(group["parent"]["name"]):
                    group["children"].append(entry)
                    continue
                if group is not None and index != page:
                    raise ValueError(
                        f"{spot}: 空の行が無いのに、前の行（{group['parent']['name']}）の続きではない行です: {name}"
                    )
                group = {"parent": entry, "children": []}
                districts[-1]["towns"].append(group)
    if city is None:
        raise ValueError(f"{where}: 全市の行がありません")
    return city, districts


def _towns_old(districts: list[dict]) -> list[dict]:
    """旧版の町の組を、町（合計と丁目・字の行）に直す。
    町の合計は、丁目・字の行の和と一致する（町と同じ名前の行があるときは、その行も足した値）。"""
    out = []
    for district in districts:
        towns = []
        for group in district["towns"]:
            parent, kids = group["parent"], group["children"]
            same = [k for k in kids if k["name"] == parent["name"]]
            others = [k for k in kids if k["name"] != parent["name"]]
            if len(same) > 1:
                raise ValueError(f"{parent['where']}: 町と同じ名前の行が複数あります: {parent['name']}")
            if kids and _sum(kids) != parent["values"]:
                raise ValueError(
                    f"{parent['where']}: {parent['name']} の合計が丁目・字の行の和と一致しません: {parent['values']} / {_sum(kids)}"
                )
            if same and not others:
                # 町の合計と、同じ名前の 1 行だけ。同じ値の 1 行にまとめる
                towns.append({"name": parent["name"], "total": parent, "leaves": []})
                continue
            towns.append(
                {
                    "name": parent["name"],
                    "total": parent,
                    "leaves": [
                        {"entry": k, "only": k["name"] == parent["name"]} for k in kids
                    ],
                }
            )
        out.append({"name": district["name"], "entry": district["entry"], "towns": towns})
    return out


def _population_new(rows: list[list], as_of: date, where: str) -> tuple[dict, list[dict]]:
    """最新版のシート（町字コード・地区名・町名・町丁字名の行と、右の表の全市・地区の合計）。"""
    if _label_date(rows[0][0], where) != as_of:
        raise ValueError(f"{where}: シートの日付が時点 {as_of} と違います: {rows[0][0]!r}")
    header = [_compact(c) for c in rows[1]]
    sub = [_compact(c) for c in rows[2]]
    if header[:5] != ["町字コード", "地区名", "町名", "町・丁字名", "人口"] or header[7] != "世帯数":
        raise ValueError(f"{where}: 見出しが想定と違います: {header!r}")
    if sub[4:7] != ["総数", "男", "女"] or header[9] != "地区名" or sub[10:13] != ["総数", "男", "女"]:
        raise ValueError(f"{where}: 見出しが想定と違います: {sub!r}")
    # 右の表: 全市と地区の合計
    totals = {}
    for index in range(3, len(rows)):
        row = rows[index]
        name = _compact(row[9]) if len(row) > 9 else ""
        if name == "":
            continue
        spot = f"{where} {index + 1}行目"
        totals[name] = _entry(name, [row[10], row[11], row[12], row[13]], spot)
    city = totals.pop("全市", None)
    if city is None or set(totals) != set(DISTRICTS):
        raise ValueError(f"{where}: 右の表の全市・地区が想定と違います: {sorted(totals)}")
    districts: list[dict] = []
    town: dict | None = None
    for index in range(3, len(rows)):
        row = rows[index]
        code = _compact(row[0])
        if code == "":
            continue
        spot = f"{where} {index + 1}行目"
        if not re.fullmatch(r"\d{6}", code):
            raise ValueError(f"{spot}: 町字コードが 6 桁の数字ではありません: {code!r}")
        district, town_name = _compact(row[1]), _town_name(row[2])
        entry = _entry(row[3], [row[4], row[5], row[6], row[7]], spot)
        entry["code"] = code
        if district not in DISTRICTS:
            raise ValueError(f"{spot}: 想定にない地区です: {district}")
        if not districts or districts[-1]["name"] != district:
            if any(d["name"] == district for d in districts):
                raise ValueError(f"{spot}: 地区の行が離れています: {district}")
            districts.append({"name": district, "entry": totals[district], "towns": []})
            town = None
        if town is None or town["name"] != town_name or town["code"] != code[:3]:
            if any(t["name"] == town_name for d in districts for t in d["towns"]):
                raise ValueError(f"{spot}: 町の行が離れています: {town_name}")
            town = {"name": town_name, "code": code[:3], "items": []}
            districts[-1]["towns"].append(town)
        town["items"].append(entry)
    out = []
    for district in districts:
        towns = []
        for town in district["towns"]:
            items = town["items"]
            only = [i for i in items if i["code"].endswith("000")]
            for item in items:
                if not item["name"].startswith(town["name"]):
                    raise ValueError(
                        f"{item['where']}: 町丁字の名前が町名（{town['name']}）で始まりません: {item['name']}"
                    )
            if len(only) > 1 or any(i["name"] != town["name"] for i in only):
                raise ValueError(f"{items[0]['where']}: 町名だけの行が想定と違います: {town['name']}")
            if len(items) == 1 and only:
                towns.append({"name": town["name"], "total": items[0], "leaves": []})
                continue
            total = {
                "name": town["name"],
                "values": _sum(items),
                "where": items[0]["where"],
            }
            towns.append(
                {
                    "name": town["name"],
                    "total": total,
                    "leaves": [
                        {"entry": i, "only": i["code"].endswith("000")} for i in items
                    ],
                }
            )
        out.append({"name": district["name"], "entry": district["entry"], "towns": towns})
    return city, out


def _check_totals(city: dict, districts: list[dict], where: str) -> None:
    """町の合計の和が地区の合計と、地区の合計の和が全市と一致すること。"""
    for district in districts:
        got = _sum([town["total"] for town in district["towns"]])
        if got != district["entry"]["values"]:
            raise ValueError(
                f"{where}: {district['name']} の合計が町の和と一致しません: {district['entry']['values']} / {got}"
            )
    got = _sum([d["entry"] for d in districts])
    if got != city["values"]:
        raise ValueError(f"{where}: 全市の合計が地区の和と一致しません: {city['values']} / {got}")
    if {d["name"] for d in districts} != set(DISTRICTS):
        raise ValueError(f"{where}: 地区がそろいません: {[d['name'] for d in districts]}")


def _population_tree(data: bytes, as_of: date, where: str) -> tuple[dict, list[dict]]:
    rows = _first_sheet(data)
    if _compact(rows[0][0]) == "町・丁字名":
        city, groups = _population_old(rows, where)
        districts = _towns_old(groups)
    elif _DATE_LABEL.search(_compact(rows[0][0])):
        city, districts = _population_new(rows, as_of, where)
    else:
        raise ValueError(f"{where}: シートの形が読めません: {rows[0][:3]!r}")
    _check_totals(city, districts, where)
    return city, districts


def _leaf_type(entry_name: str, only: bool) -> str:
    if only:
        return ROW_TOWN_ONLY
    return ROW_CHOME if _CHOME.match(entry_name) else ROW_AZA


def parse_population(as_of: date, url: str, data: bytes) -> list[dict]:
    """1 時点の行。全市の行（row_type = 市）、地区の行、その地区の町の行（町の合計）と丁目・字の行の順。"""
    city, districts = _population_tree(data, as_of, url)
    records: list[dict] = []

    def add(row_type: str, name: str, values: dict) -> None:
        if values["population_male"] + values["population_female"] != values["population_total"]:
            raise ValueError(f"{url}: {name or CITY_NAME} の男女の和が人口と一致しません: {values}")
        records.append(
            {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": len(records) + 1,
                "city_code": CITY_CODE,
                "city_and_county": CITY_NAME,
                "row_type": row_type,
                "street_address": name,
                **{key: str(values[key]) for key in _FIELDS},
                "source_url": url,
            }
        )

    add(ROW_CITY, "", city["values"])
    for district in districts:
        add(ROW_DISTRICT, district["name"], district["entry"]["values"])
        for town in district["towns"]:
            add(ROW_TOWN, town["name"], town["total"]["values"])
            for leaf in town["leaves"]:
                entry = leaf["entry"]
                name = (
                    town["name"] + TOWN_ONLY_SUFFIX
                    if leaf["only"]
                    else entry["name"]
                )
                add(_leaf_type(entry["name"], leaf["only"]), name, entry["values"])
    seen: set[tuple[str, str, str]] = set()
    for record in records:
        key = (record["row_type"], record["street_address"], "")
        if record["row_type"] != ROW_CITY and key in seen:
            raise ValueError(
                f"{url}: 同じ町丁字が複数あります: {record['row_type']} {record['street_address']}"
            )
        seen.add(key)
    return records


# ---- 町丁字別年齢別人口 ----


def _age_values(cells: list, where: str) -> tuple[int, list[int]]:
    """総数と、年齢の 121 の列（0〜119 歳、120 歳以上）の値。年齢の和が総数と一致しなければ止まる。"""
    total = _required(cells[0], where)
    ages = [_required(c, where) for c in cells[1:]]
    if sum(ages) != total:
        raise ValueError(f"{where}: 年齢の和が総数と一致しません: {sum(ages)} / {total}")
    return total, ages


def _age_leaves_by_district(url: str, rows: list[list], as_of: date) -> list[dict]:
    """地区ごとのファイル（町丁字ごとに、男・女・計の 3 行）の町丁字（町字コード 6 桁）。地区は、先頭から 2 つ目の組の名前。"""
    header = [_compact(c) for c in rows[0]]
    labels = ["町名・コード", "区分", "総数", *_AGE_COLUMNS]
    if header[: len(labels)] != labels:
        raise ValueError(f"{url}: 見出しが想定と違います: {header[:6]!r}")
    entities = []
    body = [(i, r) for i, r in enumerate(rows[1:], 1) if any(_compact(c) for c in r)]
    if len(body) % 3:
        raise ValueError(f"{url}: 行数が 3 の倍数ではありません: {len(body)}")
    for k in range(0, len(body), 3):
        (i0, r0), (i1, r1), (i2, r2) = body[k : k + 3]
        if (
            _compact(r0[1]) != "男"
            or _compact(r1[1]) != "女"
            or _compact(r2[1]) not in ("計", "総数")
        ):
            raise ValueError(f"{url} {i0 + 1}行目: 区分が男・女・計の順ではありません")
        code, name = _compact(r0[0]), _town_name(r1[0])
        if not isinstance(r0[0], str) or _compact(r2[0]) != "":
            raise ValueError(f"{url} {i0 + 1}行目: 町名・コードが読めません: {r0[0]!r}")
        sexes = {}
        for sex, row, index in (("male", r0, i0), ("female", r1, i1), ("total", r2, i2)):
            sexes[sex] = _age_values(
                row[2 : 3 + len(_AGE_COLUMNS)], f"{url} {index + 1}行目"
            )
        entities.append({"code": code, "name": name, "sexes": sexes})
    if len(entities) < 3 or entities[0]["code"] != "00" or entities[0]["name"] != "全市":
        raise ValueError(f"{url}: 先頭の組が全市ではありません")
    district = entities[1]
    if len(district["code"]) != 2 or district["name"] not in DISTRICTS:
        raise ValueError(f"{url}: 2 つ目の組が地区ではありません: {district['name']}")
    blocks = [i for i, e in enumerate(entities) if len(e["code"]) == 2]
    listed = district["name"] in AGE_DUPLICATE_BLOCKS.get(as_of, set())
    if len(blocks) > 2:
        if (
            len(blocks) != 3
            or not listed
            or entities[blocks[2]]["name"] != district["name"]
        ):
            raise ValueError(f"{url}: 地区のブロックが重複しています: {[entities[i]['name'] for i in blocks]}")
        entities = entities[: blocks[2]]
    elif listed:
        raise ValueError(
            f"{url}: 地区のブロックの重複の対応表と原典が合いません（原典が直った可能性があります）: {district['name']}"
        )
    leaves = [e for e in entities[2:] if len(e["code"]) == 6]
    for entity in entities[2:]:
        if len(entity["code"]) not in (3, 6) or not entity["code"].isdigit():
            raise ValueError(f"{url}: 想定にない町名・コードです: {entity['code']} {entity['name']}")
    for entity in entities[2:]:
        if len(entity["code"]) == 3:
            kids = [e for e in leaves if e["code"].startswith(entity["code"])]
            if not kids or any(
                sum(k["sexes"][sex][0] for k in kids) != entity["sexes"][sex][0]
                for sex in ("male", "female", "total")
            ):
                raise ValueError(
                    f"{url}: {entity['name']} の合計が町丁字の和と一致しません"
                )
    if (
        sum(e["sexes"]["total"][0] for e in leaves) != district["sexes"]["total"][0]
    ):
        raise ValueError(f"{url}: {district['name']} の合計が町丁字の和と一致しません")
    return [
        {
            "district": district["name"],
            "code": e["code"],
            "name": e["name"],
            "sexes": e["sexes"],
            "url": url,
        }
        for e in leaves
    ]


def _age_leaves_combined(
    url: str, sheets: dict[str, list[list]], as_of: date
) -> list[dict]:
    """全地区を 1 つにしたファイルの町丁字。地区ごとのシートに、左の表（町丁字 × 年齢 0〜119 歳の行。総数・男・女）と、
    右の表（町丁字の合計と、120 歳以上）、さらに右の町と地区の合計がある。"""
    if len(sheets) != len(DISTRICTS):
        raise ValueError(f"{url}: シートが {len(DISTRICTS)} 個ではありません: {list(sheets)}")
    leaves = []
    for sheet, rows in sheets.items():
        where = f"{url} {sheet}"
        if _label_date(rows[0][0], where) != as_of:
            raise ValueError(f"{where}: シートの日付が時点 {as_of} と違います: {rows[0][0]!r}")
        header = [_compact(c) for c in rows[1]]
        left = ["町コード", "町名", "町字コード", "町丁字名", "年齢(満年齢)", "総数", "男", "女"]
        right = [
            "町コード", "町名", "町字コード", "町丁字名", "総数", "男", "女",
            "65歳以上", "65歳以上男", "65歳以上女", "120歳以上", "120歳以上男", "120歳以上女",
        ]
        # 小原のシートだけ、右の表の町字コードの見出しが「新町字コード」
        header[11] = header[11].removeprefix("新")
        if header[:8] != left or header[9 : 9 + len(right)] != right:
            raise ValueError(f"{where}: 見出しが想定と違います: {header[:25]!r}")
        district = _compact(rows[2][26])
        if district not in DISTRICTS:
            raise ValueError(f"{where}: 地区の名前が読めません: {rows[2][26]!r}")
        district_total = _required(rows[2][28], where)
        by_code: dict[str, dict] = {}
        for index in range(2, len(rows)):
            row = rows[index]
            code = _compact(row[2])
            if code == "":
                continue
            spot = f"{where} {index + 1}行目"
            if not re.fullmatch(r"\d{6}", code):
                raise ValueError(f"{spot}: 町字コードが 6 桁の数字ではありません: {code!r}")
            leaf = by_code.setdefault(
                code,
                {
                    "district": district,
                    "code": code,
                    "name": _town_name(row[3]),
                    "ages": {"total": [], "male": [], "female": []},
                    "url": url,
                },
            )
            age = _int(row[4])
            if age != len(leaf["ages"]["total"]) or leaf["name"] != _town_name(row[3]):
                raise ValueError(f"{spot}: 年齢か町丁字の名前が並びと違います: {row[3]!r} {row[4]!r}")
            for sex, column in (("total", 5), ("male", 6), ("female", 7)):
                leaf["ages"][sex].append(_required(row[column], spot))
        totals = {}
        for index in range(2, len(rows)):
            row = rows[index]
            code = _compact(row[11])
            if code == "":
                continue
            spot = f"{where} {index + 1}行目"
            if code in totals:
                raise ValueError(f"{spot}: 右の表の町字コードが重複しています: {code}")
            if _town_name(row[12]) != by_code.get(code, {}).get("name"):
                raise ValueError(f"{spot}: 左の表と町丁字の名前が違います: {row[12]!r}")
            totals[code] = {
                "total": (_required(row[13], spot), _required(row[19], spot)),
                "male": (_required(row[14], spot), _required(row[20], spot)),
                "female": (_required(row[15], spot), _required(row[21], spot)),
            }
        if set(totals) != set(by_code):
            raise ValueError(f"{where}: 左の表と右の表の町丁字がそろいません")
        for code, leaf in by_code.items():
            sexes = {}
            for sex in ("total", "male", "female"):
                ages = leaf["ages"][sex]
                if len(ages) != 120:
                    raise ValueError(f"{where}: {leaf['name']} の年齢の行が {len(ages)} 個です")
                total, over = totals[code][sex]
                ages = [*ages, over]
                if sum(ages) != total:
                    raise ValueError(
                        f"{where}: {leaf['name']} の年齢の和が総数と一致しません: {sum(ages)} / {total}"
                    )
                sexes[sex] = (total, ages)
            leaf["sexes"] = sexes
            del leaf["ages"]
        if sum(l["sexes"]["total"][0] for l in by_code.values()) != district_total:
            raise ValueError(f"{where}: {district} の合計が町丁字の和と一致しません")
        leaves.extend(by_code.values())
    return leaves


def _age_leaves(files: list[tuple[str, bytes]], as_of: date) -> list[dict]:
    leaves = []
    for url, data in files:
        sheets = _sheets(data)
        first = next(iter(sheets.values()))
        if len(sheets) == 1 and _compact(first[0][0]) == "町名・コード":
            leaves.extend(_age_leaves_by_district(url, first, as_of))
        else:
            leaves.extend(_age_leaves_combined(url, sheets, as_of))
    return leaves


def _population_leaves(population: list[dict]) -> list[dict]:
    """人口の表の、年齢別人口の行になる行（丁目・字・町名のみの行と、丁目・字の行を持たない町の行）。地区は、直前の地区の行。"""
    leaves, district = [], None
    for index, record in enumerate(population):
        if record["row_type"] == ROW_DISTRICT:
            district = record["street_address"]
        elif record["row_type"] in (ROW_CHOME, ROW_AZA, ROW_TOWN_ONLY):
            leaves.append(record | {"district": district})
        elif record["row_type"] == ROW_TOWN:
            following = population[index + 1] if index + 1 < len(population) else None
            if following is None or following["row_type"] not in (
                ROW_CHOME, ROW_AZA, ROW_TOWN_ONLY
            ):
                leaves.append(record | {"district": district})
    return leaves


def _counts(record: dict) -> tuple[int, ...]:
    """人口の表の行の、人口・男・女。"""
    return tuple(int(record[f"population_{sex}"]) for sex in _SEXES)


def _swap_crossed_values(as_of: date, population: list[dict], by_key: dict) -> None:
    """POPULATION_VALUE_SWAPS の組の値が入れ替わっていれば、人口の表の行を書き換える。"""
    for district, *names in POPULATION_VALUE_SWAPS:
        rows = {r["street_address"]: r for r in population if r["street_address"] in names}
        if len(rows) != 2 or any((district, name) not in by_key for name in names):
            continue
        first, second = (rows[name] for name in names)
        ages = [
            tuple(by_key[(district, name)]["sexes"][sex][0] for sex in _SEXES)
            for name in names
        ]
        values = [_counts(first), _counts(second)]
        if ages == values:
            continue
        if ages != values[::-1]:
            raise NoFallbackError(
                f"{as_of}: {'・'.join(names)} の値が、そのままでも入れ替えても年齢別人口と一致しません: {values} / {ages}"
            )
        for field in _FIELDS:
            first[field], second[field] = second[field], first[field]
        logger.info(f"  {as_of}: {'・'.join(names)} の世帯数・人口を入れ替えました")


def parse_age(
    as_of: date, files: list[tuple[str, bytes]], population: list[dict]
) -> list[dict]:
    """1 時点の行。町丁字は、同じ時点の人口の表の行のうち、丁目・字・町名のみの行と、それらを持たない町の行。
    row_type と名前は人口の表のものにそろえる。全市・地区・町の合計の行は、原典の人口の表にあるので作らない。
    人口の表の値が入れ替わっている組は population を書き換え、そのうえで町丁字ごとの値が一致しなければ止める。"""
    leaves = _age_leaves(files, as_of)
    towns: dict[tuple[str, str], int] = {}
    for leaf in leaves:
        key = (leaf["district"], leaf["code"][:3])
        towns[key] = towns.get(key, 0) + 1
    by_key: dict[tuple[str, str], dict] = {}
    for leaf in leaves:
        name = leaf["name"]
        if leaf["code"].endswith("000") and towns[(leaf["district"], leaf["code"][:3])] > 1:
            name += TOWN_ONLY_SUFFIX
        key = (leaf["district"], name)
        if key in by_key:
            raise ValueError(f"{leaf['url']}: 町丁字が重複しています: {key}")
        by_key[key] = leaf
    keys = [(r["district"], r["street_address"]) for r in _population_leaves(population)]
    wanted_keys = set(keys)
    for (district, wrong), right in AGE_NAME_CORRECTIONS.items():
        wrong_key, right_key = (district, wrong), (district, right)
        if wrong_key in by_key and right_key not in by_key and right_key in wanted_keys:
            by_key[right_key] = by_key.pop(wrong_key)
            logger.info(f"  {as_of}: 年齢別人口の {wrong} を {right} に直しました")
    missing = [k for k in keys if k not in by_key]
    extra = [k for k in by_key if k not in wanted_keys]
    if missing or extra:
        raise ValueError(
            f"{as_of}: 年齢別人口と人口の表の町丁字が違います。人口の表だけ {missing[:5]}（{len(missing)}）、年齢別だけ {extra[:5]}（{len(extra)}）"
        )
    _swap_crossed_values(as_of, population, by_key)
    wanted = _population_leaves(population)
    for record, key in zip(wanted, keys):
        sexes = by_key[key]["sexes"]
        total, male, female = (sexes[sex][0] for sex in _SEXES)
        if _counts(record) != (total, male, female):
            raise ValueError(
                f"{as_of}: {key} の値が人口の表と一致しません: {_counts(record)} / {(total, male, female)}"
            )
        if any(t != m + f for t, m, f in zip(*(sexes[sex][1] for sex in _SEXES))):
            raise ValueError(f"{as_of}: {key} の年齢ごとの男女の和が一致しません")
    records: list[dict] = []
    for row_order, (record, key) in enumerate(zip(wanted, keys), 1):
        leaf = by_key[key]
        base = {
            "year": str(as_of.year),
            "as_of_date": as_of.isoformat(),
            "row_order": row_order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": record["row_type"],
            "street_address": record["street_address"],
            "source_url": leaf["url"],
        }
        sexes = leaf["sexes"]
        entries = [
            (AGE_TOTAL, "", "")
            + tuple(sexes[sex][0] for sex in ("total", "male", "female"))
        ]
        for k, (group, age_from, age_to) in enumerate(_AGE_LAYOUT):
            if age_from < 100:
                values = tuple(sexes[sex][1][k] for sex in ("total", "male", "female"))
            else:
                values = tuple(sum(sexes[sex][1][100:]) for sex in ("total", "male", "female"))
            entries.append(
                (group, str(age_from), "" if age_to is None else str(age_to)) + values
            )
        for group, age_from, age_to, total, male, female in entries:
            records.append(
                base
                | {
                    "age_group": group,
                    "age_from": age_from,
                    "age_to": age_to,
                    "population_total": str(total),
                    "population_male": str(male),
                    "population_female": str(female),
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
        self.lock = threading.Lock()

    def get(self, item: tuple[date, str]) -> tuple[Path, str]:
        as_of, url = item
        path = _cache_path(self.cache, url)
        with self.lock:
            fresh = url in self.done
            self.done.add(url)
        if fresh or (path.exists() and as_of.year < self.refresh_from_year):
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


def _source_entry(
    kind: str, as_of: date, page: str, url: str, status: str, fetched_at: str, row_count: int
) -> dict:
    """source.ndjson の 1 行。使わなかった時点の行は、呼び出し側が reason を足す。"""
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

    取り込んだ時点と取得元 URL は source.ndjson に記録する。最新の時点に原典の誤りがあれば、ひとつ前の時点を最新にし、
    使わなかった時点のファイルと理由も source.ndjson に記録する。ひとつ前の時点にも誤りがあれば止まる。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    pages = month_pages()
    if not pages:
        raise RuntimeError(f"ページが見つかりません: {LIST_PAGE}")
    selected = _select_points(pages)
    fetcher = _Fetcher(cache, selected[-1].year - REFRESH_YEARS + 1)
    files: dict[date, tuple[str, list[str]]] = {}
    fetched: dict[tuple[date, str], tuple[Path, str]] = {}

    def fetch(points: list[date]) -> None:
        """時点のページの CC BY 4.0 の表示と日付を確かめ、ファイルを取得する。"""
        for as_of in points:
            html = _text(pages[as_of])
            _check_page(pages[as_of], html)
            _check_page_date(pages[as_of], html, as_of)
            files[as_of] = _page_files(pages[as_of], html)
        items = [
            (as_of, url)
            for as_of in points
            for url in [files[as_of][0], *files[as_of][1]]
        ]
        with ThreadPoolExecutor(WORKERS) as pool:
            fetched.update(zip(items, pool.map(fetcher.get, items)))

    fetch(selected)
    fetched_at = datetime.now(UTC).isoformat()

    entries = []
    written: set[date] = set()
    skipped = None
    row_count = age_row_count = 0
    with (
        (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out,
        (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as age_out,
    ):
        # 最新の時点を使わないと時点の選び方が変わるので、1 時点ごとに選び直す
        while True:
            selected = _select_points(pages)
            as_of = next((p for p in selected if p not in written), None)
            if as_of is None:
                break
            if as_of not in files:
                fetch([as_of])
            population_url, age_urls = files[as_of]
            path, status = fetched[(as_of, population_url)]
            try:
                population = parse_population(as_of, population_url, path.read_bytes())
                age_files = [(url, fetched[(as_of, url)][0].read_bytes()) for url in age_urls]
                ages = parse_age(as_of, age_files, population)
            except NoFallbackError:
                raise
            except ValueError as error:
                if as_of != selected[-1]:
                    raise
                if skipped:
                    raise RuntimeError(
                        f"{as_of}: {skipped} に続いて、ひとつ前の時点にも原典の誤りがあります: {error}"
                    ) from error
                skipped = as_of
                logger.warning(f"  {as_of}: 原典の誤りがあるため使わず、ひとつ前の時点を最新にします: {error}")
                for kind, url in [("population", population_url), *(("age", u) for u in age_urls)]:
                    entry = _source_entry(kind, as_of, pages[as_of], url, "skipped", fetched_at, 0)
                    entries.append(entry | {"reason": str(error)})
                del pages[as_of]
                continue
            written.add(as_of)
            _write(out, population)
            row_count += len(population)
            entries.append(
                _source_entry(
                    "population", as_of, pages[as_of], population_url, status, fetched_at, len(population)
                )
            )
            _write(age_out, ages)
            age_row_count += len(ages)
            by_url: dict[str, int] = {}
            for record in ages:
                by_url[record["source_url"]] = by_url.get(record["source_url"], 0) + 1
            for url in age_urls:
                entries.append(
                    _source_entry(
                        "age", as_of, pages[as_of], url, fetched[(as_of, url)][1], fetched_at, by_url.get(url, 0)
                    )
                )
            logger.info(
                f"  {as_of}: population {len(population)} rows, age {len(ages)} rows"
            )
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(f"  town_population: {row_count} rows / {len(written)} points")
    logger.info(f"  town_population_by_age: {age_row_count} rows / {len(written)} points")
