"""堺市「町丁別世帯数・人口」「町丁別年齢別人口」のダウンロード。

堺市の統計ページ「町丁別世帯数・人口」「町丁別年齢別人口」（クリエイティブ・コモンズ表示 4.0 国際ライセンス）から、
住民基本台帳（外国人住民を含む）による町丁別の人口を取り込む。

- どちらも、各月末時点の全区のデータを 1 つの zip にしたファイル（平成 18 年 1 月末から）を月ごとに並べている。
  zip の中は区ごとの Excel（.xls。1 つだけ .xlsx）と PDF。
- 「町丁別世帯数・人口」: 区ごとのシートに、区の合計の行と町丁の行が並ぶ。シートはページごとに左右 2 段で、
  左の段を上から、続けて右の段を上から読む。丁目に分けた町は、丁目の行（「浅香山町１丁」）の後に、町の合計の行（名前が「計」）が付く。
- 「町丁別年齢別人口」: 区ごとのシートに、町丁が列（総数・男・女の 3 列）、年齢が行（0〜99 歳、100 以上）で並ぶ。区の合計は無い。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
時点の一覧は、ページのリンク（zip のファイル名）から作り、取り込む時点のシートは、中の日付が時点と同じことを確かめる。
"""

import calendar
import http.client
import io
import itertools
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.sakai.lg.jp/"
_TOKEI = SITE + "shisei/tokei/"
_AGE = _TOKEI + "nenreibetsu/"

POPULATION_PAGE = _TOKEI + "chouchoujinnkou.html"
# 町丁別年齢別人口の過去のデータは、年代ごとのページに分かれている
AGE_PAGES = [
    _AGE + name
    for name in (
        "kako_chouchounenrei_br02.html",
        "kako_chouchounenrei_bh30.html",
        "kako_chouchounenrei_bh29.html",
        "kako_chouchounenrei_bh27.html",
        "kako_chouchounenrei_bh24.html",
        "kako_chouchounenrei_bh25.html",
        "kako_chouchounenrei_bh20.html",
        "kako_chouchounenrei_bh19.html",
    )
]

# 取り込むのは商用利用と再配布が許諾された CC BY のファイルだけ。ページの本文に、この文（NFKC・空白なしで比べる）が無ければ止める
LICENSE_SENTENCE = "堺市オープンデータです。注記のあるものを除き、クリエイティブ・コモンズ表示4.0国際ライセンスにて提供します。"
# ページの本文にある「※」の注記は、zip の説明だけを許す（ほかの注記が付いたら、ライセンスの例外か確かめるため止める）
_ZIP_NOTE = re.compile(
    r"※各月末時点の全区(域)?のデータを1ファイルに圧縮\(zip\)しています。"
)

# 毎回取得し直す、時点の年（直近の年から数える）の数
REFRESH_YEARS = 2

# 同時に取得する数と、同一ホストへの連続リクエストの間隔（秒）、取得の再試行の回数
WORKERS = 4
REQUEST_INTERVAL = 0.3
RETRIES = 5

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "堺区": "27141",
    "中区": "27142",
    "東区": "27143",
    "西区": "27144",
    "南区": "27145",
    "北区": "27146",
    "美原区": "27147",
}

ROW_WARD, ROW_TOWN, ROW_CHOME = "区", "町丁目", "丁目"
AGE_TOTAL = "総数"
# 丁目の行に分けた町に、丁目に入らない人口を持つ行（日置荘北町など）があるときの、その行の名前の後ろにつける文字
NO_CHOME_SUFFIX = "(丁目なし)"

_ERA_START = {"令和": 2018, "平成": 1988}
_ERA_LETTER = {"R": 2018, "H": 1988}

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

# 町丁別世帯数・人口の zip（CTBSTJ）と、町丁別年齢別人口の zip（CTBNBJ）の名前
_POPULATION_ZIP = re.compile(r'href="([^"]*?([HR])(\d\d)\.(\d\d)_CTBSTJ\.zip)"')
_AGE_ZIP = re.compile(r'href="([^"]*?([HR])(\d\d)\.(\d\d)_CTBNBJ\.zip)"')

# 丁目の行の名前（浅香山町1丁、北余部西1丁目）。親の町の名前（浅香山町）と番号に分ける
_CHOME = re.compile(r"^(.+?)(\d+)(丁目|丁)$")

# 原典で同じ町丁が 2 行ある点 -> 区・町丁。区の合計と合う 1 行目を取り、2 行目は読まない（ちょうど 2 行でなければ止まる）
POPULATION_DUPLICATES: dict[date, list[tuple[str, str]]] = {}
AGE_DUPLICATES: dict[date, list[tuple[str, str]]] = {}
# 町丁別年齢別人口の町丁名 -> 町丁別世帯数・人口の名前（点・区ごと。表の町丁が原典に無い、または直した名前が人口の表に無いときは止まる）
AGE_NAME_CORRECTIONS: dict[date, dict[tuple[str, str], str]] = {
    # 2006 年 1 月末の美原区は、年齢別人口だけ丁目の書き方が違う（「丁目」が無い、さつき野は数字だけ）
    date(2006, 1, 31): {
        **{
            ("美原区", f"美原町北余部西{n}丁"): f"美原町北余部西{n}丁目"
            for n in range(1, 5)
        },
        **{
            ("美原区", f"美原町南余部西{n}丁"): f"美原町南余部西{n}丁目"
            for n in range(1, 4)
        },
        **{
            ("美原区", f"美原町さつき野西{n}"): f"美原町さつき野西{n}丁目"
            for n in range(1, 4)
        },
        **{
            ("美原区", f"美原町さつき野東{n}"): f"美原町さつき野東{n}丁目"
            for n in range(1, 4)
        },
    },
}
# 町丁別年齢別人口で、列の見出し（総数・男・女）が空欄の町丁（時点・区ごと）。値は隣の町丁と同じ並びで読む。
# 原典が直って見出しが付いたとき、または表の町丁が無いときは止まる。
# 2006 年 1 月末の堺区の南半町東1丁と南三国ヶ丘町6丁（男と女の和が総数と一致することは検査する）
AGE_LABEL_GAPS: dict[date, list[tuple[str, str]]] = {
    date(2006, 1, 31): [("堺区", "南半町東1丁"), ("堺区", "南三国ヶ丘町6丁")],
}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    """URL の中身。Content-Length より短ければ失敗にする（堺市のサーバーは、まれに zip を途中で切って返す）。"""
    time.sleep(REQUEST_INTERVAL)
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


def _text_or_blank(value: int | None) -> str:
    return "" if value is None else str(value)


def _int(value) -> int | None:
    text = _number(value)
    return int(text) if text else None


def _town_name(value) -> str:
    """町丁の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。外字や制御文字があれば止める。"""
    name = _compact(value)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(
                f"町丁の名前に読めない文字があります: {name!r} U+{ord(ch):04X}"
            )
    return name


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, number: str) -> int:
    return _ERA_START[era] + (1 if number == "元" else int(number))


def _label_date(value, where: str) -> date:
    """シートの「令和08年11月末現在」「平成18年01月末現在」の月末日。"""
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月末日?現在", _compact(value))
    if not match:
        raise ValueError(f"{where}: 日付として読めません: {value!r}")
    return _month_end(_era_year(match.group(1), match.group(2)), int(match.group(3)))


# ---- Excel ----


def _sheet_rows(name: str, data: bytes) -> list[list]:
    """先頭のシートの行（.xls は xlrd、.xlsx は openpyxl）。"""
    if name.lower().endswith(".xlsx"):
        import openpyxl

        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            return [list(row) for row in book.worksheets[0].iter_rows(values_only=True)]
        finally:
            book.close()
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    try:
        sheet = book.sheet_by_index(0)
        return [sheet.row_values(i) for i in range(sheet.nrows)]
    finally:
        book.release_resources()


class _Zip:
    """月ごとの zip。区ごとの Excel（ディレクトリ名の「_堺区」で区を決める）を、区名 -> (ファイル名, 中身) で返す。"""

    def __init__(self, path: Path, where: str):
        self.where = where
        self.members: dict[str, tuple[str, bytes]] = {}
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                # ファイル名は UTF-8 のフラグが無いと CP437 として読まれるので、CP932 に直す
                name = (
                    info.filename
                    if info.flag_bits & 0x800
                    else info.orig_filename.encode("cp437").decode("cp932")
                )
                parts = name.split("/")
                if not parts[-1].lower().endswith((".xls", ".xlsx")):
                    continue
                wards = [
                    part.rsplit("_", 1)[1]
                    for part in parts[:-1]
                    if "_" in part and part.rsplit("_", 1)[1] in WARD_CODES
                ]
                if len(wards) != 1:
                    raise ValueError(
                        f"{where}: Excel のファイルの区が読めません: {name}"
                    )
                if wards[0] in self.members:
                    raise ValueError(f"{where}: {wards[0]} の Excel が複数あります")
                self.members[wards[0]] = (parts[-1], z.read(info))
        if set(self.members) != set(WARD_CODES):
            raise ValueError(f"{where}: 区がそろいません: {sorted(self.members)}")

    def rows(self, ward: str) -> list[list]:
        name, data = self.members[ward]
        return _sheet_rows(name, data)


# ---- ページをたどって時点とファイルの URL を集める ----


def _body(html: str) -> str:
    """ページの本文（ライセンスの文と注記を探す範囲）のテキスト。"""
    start = html.find('id="CONT"')
    text = re.sub(
        r"<script.*?</script>|<style.*?</style>",
        "",
        html[max(start, 0) :],
        flags=re.DOTALL,
    )
    return unicodedata.normalize(
        "NFKC", re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", text)).replace("&nbsp;", "")
    )


def _check_page(page_url: str, html: str) -> None:
    """ページの本文に CC BY 4.0 の文があり、「※」の注記が zip の説明だけであること。"""
    body = _body(html)
    if unicodedata.normalize("NFKC", LICENSE_SENTENCE) not in body:
        raise RuntimeError(f"{page_url}: {LICENSE_SENTENCE} の文がありません")
    for note in re.findall(r"※[^※]*?。", body):
        if not _ZIP_NOTE.fullmatch(note):
            raise RuntimeError(
                f"{page_url}: zip の説明ではない注記があります。ライセンスの例外か確かめてください: {note}"
            )


def _listing(page_url: str, pattern: re.Pattern) -> dict[date, str]:
    """ページの zip のリンクを、時点（月末日）-> URL で返す。ライセンスの文が無ければ止める。"""
    html = _text(page_url)
    _check_page(page_url, html)
    found: dict[date, str] = {}
    for href, letter, year, month in pattern.findall(html):
        as_of = _month_end(_ERA_LETTER[letter] + int(year), int(month))
        url = urljoin(page_url, href)
        if as_of in found and found[as_of] != url:
            raise RuntimeError(f"{page_url}: {as_of} のリンクが複数あります")
        found[as_of] = url
    return found


def population_urls() -> dict[date, str]:
    return _listing(POPULATION_PAGE, _POPULATION_ZIP)


def age_urls() -> tuple[dict[date, str], dict[date, str]]:
    """時点 -> URL と、時点 -> そのリンクがあるページ。"""
    found: dict[date, str] = {}
    pages: dict[date, str] = {}
    for page in AGE_PAGES:
        for as_of, url in _listing(page, _AGE_ZIP).items():
            if as_of in found:
                raise RuntimeError(f"{page}: {as_of} のリンクが複数のページにあります")
            found[as_of] = url
            pages[as_of] = page
    return found, pages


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


# ---- 町丁別世帯数・人口 ----

_POPULATION_TITLE = "町丁別人口・世帯数統計表"
_FIELDS = (
    "household_total",
    "population_total",
    "population_male",
    "population_female",
)


def _page_starts(rows: list[list], title: str, where: str) -> list[int]:
    """ページ（シートの中で繰り返す、題名の行から始まるまとまり）の先頭の行。先頭の行が題名でなければ止める。"""
    starts = [i for i, row in enumerate(rows) if row and _compact(row[0]) == title]
    leading = [
        i
        for i in range(starts[0] if starts else len(rows))
        if any(_compact(c) for c in rows[i])
    ]
    if not starts or leading:
        raise ValueError(
            f"{where}: 題名「{title}」の行より前に行があるか、題名の行がありません"
        )
    return starts


def _page_date(row: list, where: str) -> date:
    """題名の行の、2 つ目以降のセルにある日付。1 つだけ読めなければ止める。"""
    cells = [cell for cell in row[1:] if _compact(cell)]
    if len(cells) != 1:
        raise ValueError(f"{where}: 題名の行の日付が 1 つではありません: {row!r}")
    return _label_date(cells[0], where)


def _check_labels(row: list, expected: dict[int, str], where: str) -> None:
    for column, label in expected.items():
        if column >= len(row) or _compact(row[column]) != label:
            raise ValueError(
                f"{where}: 見出しの「{label}」が {column + 1} 列目にありません: {row!r}"
            )


def _population_entries(rows: list[list], as_of: date, where: str) -> list[dict]:
    """ページごとに、左の段を上から、続けて右の段を上から読んだ行（名前が空で値も空の行は除く）。"""
    starts = _page_starts(rows, _POPULATION_TITLE, where) + [len(rows)]
    entries = []
    for a, b in itertools.pairwise(starts):
        here = f"{where} {a + 1}行目"
        if _page_date(rows[a], here) != as_of:
            raise ValueError(f"{here}: シートの日付が時点 {as_of} と違います")
        if b - a < 4:
            raise ValueError(f"{here}: ページに見出しがありません")
        for offset in (0, 5):
            _check_labels(
                rows[a + 1],
                {offset: "町丁名", offset + 1: "世帯数", offset + 2: "人口"},
                here,
            )
            _check_labels(
                rows[a + 2],
                {offset + 2: "総数", offset + 3: "男", offset + 4: "女"},
                here,
            )
        for offset in (0, 5):
            for index in range(a + 3, b):
                row = rows[index]
                cells = [
                    row[offset + k] if offset + k < len(row) else "" for k in range(5)
                ]
                if all(_compact(cell) == "" for cell in cells):
                    continue
                spot = f"{where} {index + 1}行目{offset + 1}列目"
                name = _compact(cells[0])
                values = [_int(cell) for cell in cells[1:]]
                if name == "":
                    raise ValueError(f"{spot}: 名前の無い行があります: {cells!r}")
                if any(v is None for v in values):
                    raise ValueError(f"{spot}: 値が空欄の行があります: {name}")
                entries.append(
                    {
                        "name": name,
                        "raw": cells[0],
                        "values": dict(zip(_FIELDS, values)),
                        "spot": spot,
                    }
                )
    return entries


def _sum_fields(items: list[dict]) -> dict[str, int]:
    return {key: sum(item["values"][key] for item in items) for key in _FIELDS}


def _structure(entries: list[dict], where: str) -> list[dict]:
    """行を、町丁（plain）、丁目の行の後ろに「計」がある町（group）、「計」の無い丁目の行（orphan）に分ける。
    「計」は、直前に並ぶ同じ町の丁目の行の和（町の名前の行が丁目の前にあるときは、その行も足した値）と一致しなければ止まる。"""
    nodes: list[dict] = []
    run: list[dict] = []

    def flush() -> None:
        for entry in run:
            nodes.append({"kind": "orphan", "entry": entry})
        run.clear()

    for entry in entries:
        name = entry["name"]
        if name == "計":
            if not run:
                raise ValueError(f"{entry['spot']}: 「計」の前に丁目の行がありません")
            parent = _CHOME.match(run[0]["name"]).group(1)
            previous = (
                nodes[-1]
                if nodes
                and nodes[-1]["kind"] == "plain"
                and nodes[-1]["entry"]["name"] == parent
                else None
            )
            if _sum_fields(run) == entry["values"]:
                if previous is not None:
                    raise ValueError(
                        f"{entry['spot']}: 「計」が丁目の行の和と一致するのに、同じ名前の行があります: {parent}"
                    )
                residual = None
            elif (
                previous is not None
                and _sum_fields(run + [previous["entry"]]) == entry["values"]
            ):
                residual = nodes.pop()["entry"]
            else:
                raise ValueError(
                    f"{entry['spot']}: 「計」が{parent}の丁目の行の和と一致しません: {entry['values']} / {_sum_fields(run)}"
                )
            nodes.append(
                {
                    "kind": "group",
                    "parent": parent,
                    "total": entry,
                    "residual": residual,
                    "children": list(run),
                }
            )
            run.clear()
            continue
        match = _CHOME.match(name)
        if match:
            if run and _CHOME.match(run[0]["name"]).group(1) != match.group(1):
                flush()
            run.append(entry)
        else:
            flush()
            nodes.append({"kind": "plain", "entry": entry})
    flush()
    return nodes


def _remove_duplicates(
    nodes_by_ward: dict[str, list[dict]], table, as_of: date, where: str
) -> None:
    """表の町丁を 1 行目だけにする（plain の行だけが対象）。表に無い重複があれば止まる。"""
    listed = set(table.get(as_of, []))
    for ward, nodes in nodes_by_ward.items():
        names = [
            node["entry"]["name"]
            for node in nodes
            if node["kind"] in ("plain", "orphan")
        ]
        for name in sorted(set(names)):
            count = names.count(name)
            if (ward, name) in listed:
                if count != 2:
                    raise ValueError(
                        f"{where}: {ward}{name} が {count} 行です（2 行のはず。原典が直った可能性があります）"
                    )
                seen = False
                kept = []
                for node in nodes:
                    if (
                        node["kind"] in ("plain", "orphan")
                        and node["entry"]["name"] == name
                    ):
                        if seen:
                            continue
                        seen = True
                    kept.append(node)
                nodes_by_ward[ward] = nodes = kept
            elif count > 1:
                raise ValueError(f"{where}: {ward}{name} が {count} 行あります")
    for ward, name in listed:
        if all(
            node.get("entry", {}).get("name") != name for node in nodes_by_ward[ward]
        ):
            raise ValueError(f"{where}: {ward}{name} が原典にありません")


def _ward_rows(nodes: list[dict]) -> list[tuple[str, str, dict]]:
    """区の下の行 (行の区分, 名前, 値)。町の合計の行（group）、その後に丁目に入らない行、丁目の行の順。"""
    out: list[tuple[str, str, dict]] = []
    for node in nodes:
        if node["kind"] in ("plain", "orphan"):
            out.append(
                (ROW_TOWN, _town_name(node["entry"]["raw"]), node["entry"]["values"])
            )
            continue
        out.append((ROW_TOWN, node["parent"], node["total"]["values"]))
        if node["residual"] is not None:
            out.append(
                (
                    ROW_CHOME,
                    node["parent"] + NO_CHOME_SUFFIX,
                    node["residual"]["values"],
                )
            )
        for child in node["children"]:
            out.append((ROW_CHOME, _town_name(child["raw"]), child["values"]))
    return out


def parse_population(as_of: date, url: str, zip_: _Zip) -> list[dict]:
    """1 時点の行。区ごとに、区の合計の行（row_type = 区）の後に、町丁目・丁目の行が続く。"""
    nodes_by_ward: dict[str, list[dict]] = {}
    totals: dict[str, dict] = {}
    for ward in WARD_CODES:
        where = f"{url} {ward}"
        entries = _population_entries(zip_.rows(ward), as_of, where)
        if not entries or entries[0]["name"] != ward:
            raise ValueError(
                f"{where}: 先頭の行が区の合計（{ward}）ではありません: {entries[:1]!r}"
            )
        totals[ward] = entries[0]["values"]
        for entry in entries[1:]:
            if entry["name"] in WARD_CODES:
                raise ValueError(
                    f"{entry['spot']}: 区の合計の行が重複しています: {entry['name']}"
                )
        nodes_by_ward[ward] = _structure(entries[1:], where)
    _remove_duplicates(nodes_by_ward, POPULATION_DUPLICATES, as_of, url)
    records: list[dict] = []
    for ward, code in WARD_CODES.items():
        for row_type, name, values in [(ROW_WARD, "", totals[ward])] + _ward_rows(
            nodes_by_ward[ward]
        ):
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": code,
                    "city_and_county": ward,
                    "row_type": row_type,
                    "street_address": name,
                    **{key: str(value) for key, value in values.items()},
                    "source_url": url,
                }
            )
    return records


# ---- 町丁別年齢別人口 ----

_AGE_TITLE = "町丁別年齢別人口統計表"
_SEXES = ("total", "male", "female")
_SEX_LABELS = ("総数", "男", "女")
# 年齢の行: (age_group, age_from, age_to)。0〜99 歳は 1 歳ごと、100 歳以上は上限なし
_AGE_LAYOUT = [(f"{age}歳", age, age) for age in range(100)] + [
    ("100歳以上", 100, None)
]


def _age_blocks(rows: list[list], as_of: date, ward: str, where: str) -> list[dict]:
    """シートのブロック（4 町丁ずつの 12 列）を左から順に読んだ町丁のリスト。
    町丁ごとに、総数・男・女の 3 列。年齢の行は 0〜99 の数、「100以上」、「総数」の順。その下の 5 歳階級などの行は読まない。"""
    starts = _page_starts(rows, _AGE_TITLE, where) + [len(rows)]
    gaps = {name for w, name in AGE_LABEL_GAPS.get(as_of, []) if w == ward}
    used_gaps: set[str] = set()
    towns = []
    for a, b in itertools.pairwise(starts):
        here = f"{where} {a + 1}行目"
        if _page_date(rows[a], here) != as_of:
            raise ValueError(f"{here}: シートの日付が時点 {as_of} と違います")
        if b - a < 3 + len(_AGE_LAYOUT) + 1:
            raise ValueError(f"{here}: ブロックの行が足りません")
        header, sexes = rows[a + 1], rows[a + 2]
        if _compact(header[0]) != "年齢":
            raise ValueError(f"{here}: 見出しの「年齢」がありません: {header!r}")
        # 年齢の行の見出し
        for k, (_, age, _) in enumerate(_AGE_LAYOUT):
            label = rows[a + 3 + k][0]
            ok = (
                (
                    isinstance(label, (int, float))
                    and not isinstance(label, bool)
                    and label == age
                )
                if age < 100
                else _compact(label) == "100以上"
            )
            if not ok:
                raise ValueError(
                    f"{here}: 年齢の行 {a + 4 + k} 行目が {age} 歳ではありません: {label!r}"
                )
        total_row = a + 3 + len(_AGE_LAYOUT)
        if _compact(rows[total_row][0]) != AGE_TOTAL:
            raise ValueError(
                f"{here}: 年齢の行の下に「総数」の行がありません: {rows[total_row][0]!r}"
            )
        width = max(len(header), len(sexes))
        blank = False
        for column in range(1, width, 3):
            name = _compact(header[column]) if column < len(header) else ""
            labels = [
                _compact(sexes[column + k]) if column + k < len(sexes) else ""
                for k in range(3)
            ]
            if name == "":
                # ブロックの最後で、町丁が 4 つに満たないときの空の列。値も空欄でなければ止める
                blank = True
                if any(labels) or any(
                    _compact(rows[r][column + k])
                    for r in range(a + 3, total_row + 1)
                    for k in range(3)
                    if column + k < len(rows[r])
                ):
                    raise ValueError(
                        f"{here}: 名前の無い列に値があります: {column + 1} 列目"
                    )
                continue
            if blank:
                raise ValueError(f"{here}: 名前の無い列の右に町丁があります: {name}")
            if name.removeprefix("※") in gaps and not any(labels):
                used_gaps.add(name.removeprefix("※"))
            elif tuple(labels) != _SEX_LABELS:
                raise ValueError(
                    f"{here}: {name} の列の見出しが総数・男・女ではありません: {labels!r}"
                )
            data = {}
            for k, sex in enumerate(_SEXES):
                cells = [rows[a + 3 + i][column + k] for i in range(len(_AGE_LAYOUT))]
                values = [_int(cell) for cell in cells]
                total = _int(rows[total_row][column + k])
                if total is None:
                    raise ValueError(f"{here}: {name} の総数が空欄です")
                data[sex] = {"total": total, "ages": values}
            blanks = [v is None for sex in _SEXES for v in data[sex]["ages"]]
            if any(blanks) and not all(blanks):
                raise ValueError(f"{here}: {name} の年齢別の値の一部だけが空欄です")
            # 「※」は、年齢別の値が空欄で数値を別の町丁に含めた町丁と、その含めた先の町丁の名前に付く（含めた先は注記に書いてある）
            hidden = all(blanks)
            town = {
                "name": _town_name(header[column]).removeprefix("※"),
                "hidden": hidden,
                "sexes": data,
                "spot": f"{here} {column + 1}列目",
            }
            towns.append(town)
    if gaps != used_gaps:
        raise ValueError(
            f"{where}: 見出しが空欄の町丁の対応表と原典が合いません（原典が直った可能性があります）: {sorted(gaps - used_gaps)}"
        )
    return towns


def _apply_age_names(
    towns: list[dict], ward: str, leaves: dict[str, str], as_of: date, where: str
) -> list[dict]:
    """町丁別年齢別人口の名前を、同じ時点・区の人口の表の名前にそろえる。
    人口の表の行にある名前、または丁目に入らない行の名前（「日置荘北町(丁目なし)」の「日置荘北町」）だけを許し、ほかは止める。
    AGE_NAME_CORRECTIONS の名前は、原典に無ければ止まる。"""
    table = {
        key[1]: right
        for key, right in AGE_NAME_CORRECTIONS.get(as_of, {}).items()
        if key[0] == ward
    }
    names = {town["name"] for town in towns}
    for wrong, right in table.items():
        if wrong not in names:
            raise ValueError(
                f"{where}: 名前の対応表の町丁が {ward} にありません: {wrong}（原典が直った可能性があります）"
            )
        if right in names or right not in leaves:
            raise ValueError(
                f"{where}: 対応表の {right} がすでに原典にあるか、人口の表にありません"
            )
    aliases = {
        name[: -len(NO_CHOME_SUFFIX)]: name
        for name in leaves
        if name.endswith(NO_CHOME_SUFFIX)
    }
    for town in towns:
        name = table.get(town["name"], town["name"])
        if name not in leaves:
            if name in aliases:
                name = aliases[name]
            else:
                raise ValueError(
                    f"{town['spot']}: {ward}{town['name']} が人口の表にありません"
                )
        town["name"] = name
    return towns


def _remove_age_duplicates(
    towns: list[dict], ward: str, as_of: date, where: str
) -> list[dict]:
    names = [town["name"] for town in towns]
    listed = {name for w, name in AGE_DUPLICATES.get(as_of, []) if w == ward}
    kept, seen = [], set()
    for town in towns:
        count = names.count(town["name"])
        if town["name"] in listed:
            if count != 2:
                raise ValueError(
                    f"{where}: {ward}{town['name']} が {count} 行です（2 行のはず。原典が直った可能性があります）"
                )
            if town["name"] in seen:
                continue
            seen.add(town["name"])
        elif count > 1:
            raise ValueError(f"{where}: {ward}{town['name']} が {count} 行あります")
        kept.append(town)
    for name in listed - seen:
        raise ValueError(f"{where}: {ward}{name} が原典にありません")
    return kept


def parse_age(as_of: date, url: str, zip_: _Zip, population: list[dict]) -> list[dict]:
    """1 時点の行。町丁は、同じ時点の人口の表の行（丁目に分けた町は丁目の行）のうち、年齢別人口に載っているもの。
    row_type と名前は人口の表のものにそろえる。区の合計の行は、原典に無いので作らない。"""
    leaf_types: dict[str, dict[str, str]] = {ward: {} for ward in WARD_CODES}
    parents: dict[str, set[str]] = {ward: set() for ward in WARD_CODES}
    for record in population:
        if record["row_type"] != ROW_WARD:
            leaf_types[record["city_and_county"]][record["street_address"]] = record[
                "row_type"
            ]
    for record in population:
        if record["row_type"] == ROW_CHOME:
            ward, name = record["city_and_county"], record["street_address"]
            match = _CHOME.match(name)
            parents[ward].add(
                match.group(1) if match else name[: -len(NO_CHOME_SUFFIX)]
            )
    # 丁目の行を持つ町の合計の行（町丁目）は、年齢別人口には並ばない
    leaves = {
        ward: {
            name: kind
            for name, kind in types.items()
            if not (kind == ROW_TOWN and name in parents[ward])
        }
        for ward, types in leaf_types.items()
    }
    records: list[dict] = []
    row_order = 0
    for ward, code in WARD_CODES.items():
        where = f"{url} {ward}"
        towns = _age_blocks(zip_.rows(ward), as_of, ward, where)
        # 年齢別の値が空欄の町丁は、数値が別の町丁に含まれている（原典の注記）ので、行を作らない
        towns = [town for town in towns if not town["hidden"]]
        towns = _apply_age_names(towns, ward, leaves[ward], as_of, where)
        towns = _remove_age_duplicates(towns, ward, as_of, where)
        for town in towns:
            row_order += 1
            sexes = town["sexes"]
            base = {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": row_order,
                "city_code": code,
                "city_and_county": ward,
                "row_type": leaves[ward][town["name"]],
                "street_address": town["name"],
                "source_url": url,
            }
            entries = [
                (
                    AGE_TOTAL,
                    "",
                    "",
                    sexes["total"]["total"],
                    sexes["male"]["total"],
                    sexes["female"]["total"],
                )
            ]
            for k, (group, age_from, age_to) in enumerate(_AGE_LAYOUT):
                entries.append(
                    (
                        group,
                        str(age_from),
                        "" if age_to is None else str(age_to),
                        _text_or_blank(sexes["total"]["ages"][k]),
                        _text_or_blank(sexes["male"]["ages"][k]),
                        _text_or_blank(sexes["female"]["ages"][k]),
                    )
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
    return cache / url.split("?")[0].rsplit("/", 1)[-1]


def _check_file(path: Path, url: str) -> None:
    """壊れていない zip であること（エラーページの HTML や、途中で切れたファイルを取り込まないため）。"""
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
    except zipfile.BadZipFile as error:
        raise OSError(f"{url}: zip として読めません: {error}") from error
    if bad is not None:
        raise OSError(f"{url}: zip の中のファイルが壊れています: {bad}")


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
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _source_entry(
    kind: str,
    as_of: date,
    page: str,
    url: str,
    status: str,
    fetched_at: str,
    row_count: int,
) -> dict:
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

    population_links = population_urls()
    age_links, age_pages = age_urls()
    if not population_links or not age_links:
        raise RuntimeError(f"ファイルが見つかりません: {POPULATION_PAGE} {AGE_PAGES}")
    population_selected, age_selected = (
        _select_points(population_links),
        _select_points(age_links),
    )
    if population_selected != age_selected:
        raise RuntimeError(
            f"世帯数・人口と年齢別人口の時点が違います: {population_selected} / {age_selected}"
        )
    logger.info(
        f"  points: {len(population_selected)} ({population_selected[0]} - {population_selected[-1]})"
    )

    fetcher = _Fetcher(cache, population_selected[-1].year - REFRESH_YEARS + 1)
    items = [(as_of, population_links[as_of]) for as_of in population_selected] + [
        (as_of, age_links[as_of]) for as_of in age_selected
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        files = dict(zip(items, pool.map(fetcher.get, items)))
    fetched_at = datetime.now(UTC).isoformat()

    entries = []
    row_count = age_row_count = 0
    with (
        (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out,
        (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as age_out,
    ):
        for as_of in population_selected:
            url, age_url = population_links[as_of], age_links[as_of]
            path, status = files[(as_of, url)]
            population = parse_population(as_of, url, _Zip(path, url))
            _write(out, population)
            row_count += len(population)
            entries.append(
                _source_entry(
                    "population",
                    as_of,
                    POPULATION_PAGE,
                    url,
                    status,
                    fetched_at,
                    len(population),
                )
            )
            age_path, age_status = files[(as_of, age_url)]
            ages = parse_age(as_of, age_url, _Zip(age_path, age_url), population)
            _write(age_out, ages)
            age_row_count += len(ages)
            entries.append(
                _source_entry(
                    "age",
                    as_of,
                    age_pages[as_of],
                    age_url,
                    age_status,
                    fetched_at,
                    len(ages),
                )
            )
            logger.info(
                f"  {as_of}: population {len(population)} rows, age {len(ages)} rows"
            )
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)

    logger.info(
        f"  town_population: {row_count} rows / {len(population_selected)} points"
    )
    logger.info(
        f"  town_population_by_age: {age_row_count} rows / {len(age_selected)} points"
    )
