"""仙台市「町名別年齢（各歳）別住民基本台帳人口」の Excel を取得して NDJSON にする。

仙台市のページ（chomebetsu.html）は、1989 年から毎年 10 月 1 日、2001 年から 4 月 1 日、2016 年から 1 月 1 日の時点の Excel を載せている。
このうち、各年の 1 月 1 日に最も近い時点（183 日以内。同じ近さなら早いほう）と、最新の時点だけを取り込む（_select_points）。
区分は年代で変わる。

- 1989〜2007 年: 区ごとに総数・男・女の 3 シート。町丁目・大字の行。0〜19 歳は 1 歳階級、20 歳以降は 5 歳階級。
  秘匿した町の行は人口が「x」で、人数は合算先の町の行に入る。見出しは 2 行
- 2008〜2009 年: 同じ 3 シート。0〜99 歳は 1 歳階級、100 歳以上。2008 年 4 月は 100〜110 歳が 1 歳ごと
- 2010 年以降: 同じ 3 シート。町丁目・大字・小字の行（大字の下に「（大字計）」の行と小字の行）。人口が少ない行は、世帯数と人口は載せ、
  年齢別が「x」になる

先頭のシートは、仙台市と区の合計（世帯数・総数・男・女・年齢階級）で、市と区の行にする。

列は見出しの文字で決める。1 つの時点は、町丁目の行（世帯数・総数・男・女・年齢）と、市・区の合計の行にして、
town_population.ndjson（世帯数と人口）と town_population_by_age.ndjson（年齢階級を配列にした行）に書く。
年齢階級の配列は dbt の raw で縦に展開する。型変換は dbt 側で行う。

公開済みの時点にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い時点は取得済みのファイルを使う。

出典: 仙台市「町名別年齢（各歳）別住民基本台帳人口」
https://www.city.sendai.jp/chosatoke/shise/toke/jinko/chomebetsu.html
利用条件: クリエイティブ・コモンズ表示 4.0 国際ライセンス（ページの各ファイルに明記。表示が無いファイルは取り込まない）
"""

import json
import logging
import re
import ssl
import time
import unicodedata
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

PAGE_URL = "https://www.city.sendai.jp/chosatoke/shise/toke/jinko/chomebetsu.html"

# 取り込むのは、ページで CC BY 4.0 の表示が付いたファイルだけ。表示が無ければ止める
LICENSE_MARK = "クリエイティブ・コモンズ表示4.0国際ライセンス"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.3

CITY_CODE = "04100"
CITY_NAME = "仙台市"

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "青葉区": "04101",
    "宮城野区": "04102",
    "若林区": "04103",
    "太白区": "04104",
    "泉区": "04105",
}

# シート名の先頭にある区の名前（「宮城野（総数）」のように「区」が無い年がある）
_WARD_STEMS = {name.removesuffix("区"): name for name in WARD_CODES}

# 行の区分。字は、町丁目の行（大字）の下に並ぶ小字の行
ROW_CITY = "市"
ROW_WARD = "区"
ROW_TOWN = "町丁目"
ROW_SUB = "字"

_SOURCE_FILENAME = "source.ndjson"
_TOWN_FILENAME = "town_population.ndjson"
_AGE_FILENAME = "town_population_by_age.ndjson"

# 年齢階級の見出し。「0歳」「100歳以上」（1 歳階級）、「20～24歳」（5 歳階級）。「（再掲）0～4歳」は階級ではない
_AGE_RE = re.compile(r"^(\d+)(?:[~～〜](\d+))?歳(以上)?$")

_ERAS = {"昭和": 1925, "平成": 1988, "令和": 2018}
_ERA_DATE_RE = re.compile(r"(昭和|平成|令和)(元|\d+)年(\d+)月(\d+)日?現在")

# 原典が秘匿する値
_SUPPRESSED = ("x", "ｘ", "×", "X")

# 秘匿した町の印。「片平２丁目 ※1」（秘匿した町）、「片平１丁目 ＠1」（合算先の町）、秘匿合算の列の「*1」「@1」
_MARK_RE = re.compile(r"[@※*＊]\d*$")


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=180, context=_context()).read()


def _context() -> ssl.SSLContext | None:
    """証明書の検証に certifi があればその CA を使う（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _clean(value) -> str:
    """全角を半角にそろえ、空白をすべて除く（「青葉町   」「赤坂１丁目 」を比べられる形にする）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _number(value) -> int | None:
    """数値のセルを整数にする。空欄と、原典が秘匿する「x」は None、「-」は 0。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return int(value)
    text = _clean(value).replace(",", "")
    if text == "" or text in _SUPPRESSED:
        return None
    if text == "-":
        return 0
    if not re.fullmatch(r"-?\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return int(float(text))


def _era_date(text: str) -> date | None:
    """「平成２3年10月1日現在」「令和元年10月1日現在」の日付。日付が無い文字は None。"""
    match = _ERA_DATE_RE.search(unicodedata.normalize("NFKC", text))
    if not match:
        return None
    era, year, month, day = match.groups()
    return date(_ERAS[era] + (1 if year == "元" else int(year)), int(month), int(day))


def _age_group(label: str) -> tuple[str, int, int | None] | None:
    """年齢階級の見出しを (age_group, age_from, age_to) にする。階級でない見出し（「（再掲）0～4歳」）は None。

    age_group は「0歳」「20～24歳」（全角の「～」）、「100歳以上」の形。100 歳からは、1 歳ごとの列も「100歳以上」にする。
    """
    match = _AGE_RE.match(_clean(label))
    if not match:
        return None
    low, high, over = match.groups()
    low = int(low)
    if low >= 100 and not high:
        return "100歳以上", 100, None
    if over:
        return f"{low}歳以上", low, None
    if high:
        return f"{low}～{int(high)}歳", low, int(high)
    return f"{low}歳", low, low


# ---- ページから取り込む資料を選ぶ ----


def _links(html: str, page_url: str) -> dict[date, str]:
    """ページの Excel のリンクを 集計時点 -> URL にする。

    集計時点はリンクの文言「令和8年10月1日現在」から読む。CC BY 4.0 の表示が無いリンクと、同じ時点のリンクが複数あるときは止める。
    """
    found: dict[date, str] = {}
    for match in re.finditer(r'<a [^>]*href="([^"]+\.xlsx)"[^>]*>(.*?)</a>', html, re.DOTALL):
        href, body = match.groups()
        if "documents/" not in href:
            continue
        url = urljoin(page_url, href)
        as_of = _era_date(re.sub(r"<[^>]+>", "", body))
        if as_of is None:
            raise ValueError(f"リンクの文言から日付が読めません: {url} {body!r}")
        if LICENSE_MARK not in _clean(body):
            raise ValueError(f"{url}: CC BY 4.0 の表示がありません: {body!r}")
        if found.get(as_of, url) != url:
            raise ValueError(f"{as_of} のリンクが複数あります: {found[as_of]} {url}")
        found[as_of] = url
    if not found:
        raise RuntimeError("Excel のリンクが見つかりません")
    return dict(sorted(found.items()))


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


# ---- Excel の読み取り ----


def _sheets(path: Path) -> list[tuple[str, list[list]]]:
    """Excel の (シート名, 行のリスト) を順に返す（.xlsx を openpyxl で読む）。"""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [(sheet.title, [list(row) for row in sheet.iter_rows(values_only=True)]) for sheet in book.worksheets]
    finally:
        book.close()


def _sheet_ward(name: str) -> tuple[str, str]:
    """シート名「青葉区（合計）」「宮城野（男性）」を (区名, total・male・female) にする。区は名前で決める。"""
    text = _clean(name)
    ward = next((full for stem, full in _WARD_STEMS.items() if text.startswith(stem)), None)
    if ward is None:
        raise ValueError(f"区のシートとして読めません: {name!r}")
    rest = text[len(ward.removesuffix("区")) :].removeprefix("区")
    if "男" in rest:
        return ward, "male"
    if "女" in rest:
        return ward, "female"
    if "合計" in rest or "総数" in rest:
        return ward, "total"
    raise ValueError(f"シートの男女の区分が読めません: {name!r}")


class _Layout:
    """シートの見出しから決めた列。名前・世帯数・秘匿合算・総数・年齢階級（階級ごとの列のリスト）。"""

    def __init__(self, rows: list[list], what: str, *, towns: bool = True):
        header = next((i for i, row in enumerate(rows[:8]) if any(_clean(c) in ("0歳",) for c in row)), None)
        if header is None:
            raise ValueError(f"{what}: 年齢階級の見出しの行（0歳）が見つかりません")
        self.header = header
        cells = [[_clean(c) for c in row] for row in rows[: header + 1]]
        width = max(len(row) for row in cells)
        labels = [[row[j] if j < len(row) else "" for row in cells] for j in range(width)]
        self.household = next((j for j, col in enumerate(labels) if any(c.startswith("世帯") for c in col)), None)
        self.mark = next((j for j, col in enumerate(labels) if any("秘匿" in c for c in col)), None)
        self.name = next((j for j, col in enumerate(labels) if any("町名" in c and "カナ" not in c for c in col)), None)
        groups: dict[tuple[str, int, int | None], list[int]] = {}
        for j, cell in enumerate(cells[header]):
            group = _age_group(rows[header][j])
            if group is not None:
                groups.setdefault(group, []).append(j)
        self.ages = list(groups.items())
        if not self.ages:
            raise ValueError(f"{what}: 年齢階級の列が見つかりません")
        self.total = min(j for _, js in self.ages for j in js) - 1
        if towns and self.name is None:
            # 見出しに「町名」が無い年（2008 年）は、世帯数または総数の列の左が名前（カナの列は更に左）
            self.name = (self.household if self.household is not None else self.total) - 1
        if self.total in (self.name, self.household):
            raise ValueError(f"{what}: 総数の列が見つかりません")
        self.labels = [group for group, _ in self.ages]

    def values(self, row: list) -> list[int | None]:
        """総数と年齢階級の値。100 歳以上は、1 歳ごとの列があるときは合計する（1 つでも秘匿なら None）。

        年齢階級のセルに 1 つでも秘匿（x）があれば、その行の年齢階級はすべて None にする（秘匿する行は階級がすべて x）。
        """
        row = list(row) + [None] * (max(j for _, js in self.ages for j in js) + 1 - len(row))
        out = [_number(row[self.total])]
        if any(_clean(row[j]) in _SUPPRESSED for _, js in self.ages for j in js):
            return out + [None] * len(self.ages)
        for _, columns in self.ages:
            cells = [_number(row[j]) for j in columns]
            out.append(None if any(c is None for c in cells) else sum(cells))
        return out


def _sheet_date(rows: list[list]) -> date | None:
    for row in rows[:4]:
        for cell in row:
            if (found := _era_date("" if cell is None else str(cell))) is not None:
                return found
    return None


def _parse_overview(rows: list[list], what: str) -> dict[tuple[str, str], dict]:
    """先頭のシート（行政区別・男女別）。(区または仙台市, total・male・female) -> {household, values, labels}。

    行は区ごとに 合計・男・女 の 3 行で、最後が仙台市計。
    """
    layout = _Layout(rows, what, towns=False)
    out: dict[tuple[str, str], dict] = {}
    for row in rows[layout.header + 1 :]:
        row = list(row) + [None] * (layout.total + 1 - len(row))
        area, sex = _clean(row[0]), _clean(row[1])
        if not area and not sex:
            continue
        if area == "仙台市計":
            area = CITY_NAME
        elif area not in WARD_CODES:
            raise ValueError(f"{what}: 区として読めません: {row[0]!r}")
        kind = {"合計": "total", "男": "male", "女": "female"}.get(sex)
        if kind is None:
            raise ValueError(f"{what}: 男女の区分が読めません: {row[1]!r}")
        if (area, kind) in out:
            raise ValueError(f"{what}: {area} の {sex} の行が重複します")
        out[(area, kind)] = {
            "household": _number(row[layout.household]) if kind == "total" else None,
            "values": layout.values(row),
            "labels": layout.labels,
        }
    if set(out) != {(a, k) for a in (CITY_NAME, *WARD_CODES) for k in ("total", "male", "female")}:
        raise ValueError(f"{what}: 市と 5 区の 合計・男・女 の行がそろいません: {sorted(out)}")
    return out


def _is_total_name(name: str, ward: str) -> bool:
    """区の合計の行の名前。「合計」「青葉区（総数）」「宮城野（男性）」。"""
    stem = ward.removesuffix("区")
    return name in ("合計", "計") or re.fullmatch(rf"{stem}区?\((?:総数|合計|男性|女性|男|女)\)", name) is not None


def _parse_ward_sheet(rows: list[list], ward: str, what: str) -> tuple[list[dict], dict, list]:
    """区の 1 つのシートを (町丁目の行のリスト, 区の合計の行, 年齢階級) にする。行は {name, mark, household, values}。

    区の合計の行は、名前が「合計」「青葉区（総数）」のもの、または 1989〜2007 年の先頭にある「青葉区計」。
    名前が無いのに値がある行は、行の読み落としなので止める。
    """
    layout = _Layout(rows, what)
    width = max(layout.total, layout.name, layout.household or 0, layout.mark or 0) + 1
    towns: list[dict] = []
    total_rows: list[dict] = []
    ended = False  # 区の合計の行（末尾にあるもの）より後ろ。値の無い行か 0 だけの行しか無い
    for index, row in enumerate(rows[layout.header + 1 :], start=layout.header + 2):
        row = list(row) + [None] * (width - len(row))
        if ended:
            if any(c not in (None, "", 0) for c in row):
                raise ValueError(f"{what} {index}行目: 区の合計の行の後ろに値のある行があります: {row[: layout.total + 1]}")
            continue
        name = _clean(row[layout.name])
        mark = _MARK_RE.search(name)
        if layout.mark is not None:
            mark_cell = _clean(row[layout.mark])
            if mark_cell and not _MARK_RE.fullmatch(mark_cell):
                raise ValueError(f"{what} {index}行目: 秘匿合算の印が読めません: {row[layout.mark]!r}")
        else:
            mark_cell = ""
        if mark:
            name, mark_cell = name[: mark.start()], mark.group()
        if not name:
            first = _clean(row[0])
            if first in (f"{ward}計", f"{ward.removesuffix('区')}計"):
                name = first
            elif any(c not in (None, "") for c in row):
                raise ValueError(f"{what} {index}行目: 名前が無い行に値があります: {row[: layout.total + 1]}")
            else:
                continue
        entry = {
            "name": name,
            "mark": mark_cell,
            "household": _number(row[layout.household]) if layout.household is not None else None,
            "values": layout.values(row),
        }
        if _is_total_name(name, ward) or name in (f"{ward}計", f"{ward.removesuffix('区')}計"):
            total_rows.append(entry)
            ended = not name.endswith("計") or name in ("合計", "計")
        else:
            towns.append(entry)
    if len(total_rows) != 1:
        raise ValueError(f"{what}: 区の合計の行が {len(total_rows)} 行あります（1 行のはず）")
    if not towns:
        raise ValueError(f"{what}: 町丁目の行がありません")
    return towns, total_rows[0], layout.labels


def _record(order, code, city_name, row_type, street, household, labels, total, male, female, url) -> dict:
    """標準キーの行。total・male・female は 総数 + 年齢階級の人口（総数の位置が先頭）。"""
    return {
        "row_order": order,
        "city_code": code,
        "city_and_county": city_name,
        "row_type": row_type,
        "street_address": street,
        "household_total": household,
        "population_total": total[0],
        "population_male": male[0],
        "population_female": female[0],
        "source_url": url,
        "age_group": ["総数"] + [g[0] for g in labels],
        "age_from": [None] + [g[1] for g in labels],
        "age_to": [None] + [g[2] for g in labels],
        "age_total": total,
        "age_male": male,
        "age_female": female,
    }


_VARIANTS = str.maketrans({"ヶ": "ケ", "鉤": "鈎"})


def _key(name: str) -> str:
    """総数・男・女のシートの行を対応させる名前。シートによって「（大字計）」が付かない行と、「ヶ」「ケ」、「鈎」「鉤」の表記の違う行がある。"""
    return (_parent_name(name) or name).translate(_VARIANTS)


def _by_name(towns: list[dict]) -> dict[tuple[str, int], dict]:
    """町丁目の行を (名前, 同じ名前の何番目か) で引けるようにする。"""
    seen: Counter = Counter()
    out = {}
    for town in towns:
        key = _key(town["name"])
        out[(key, seen[key])] = town
        seen[key] += 1
    return out


def _match(arranged: list[tuple[dict, str, str]], other: dict[tuple[str, int], dict], what: str) -> list[dict]:
    """総数のシートの町丁目の行（arranged の順）に、男または女のシートの行を対応させる。

    名前（_key）が同じ行どうしを対応させる。名前の違う行（シートの誤字）が残ったときは、残った行を出てくる順に対応させる。
    対応させた行の人口が、男と女の和になることは呼び出し側が確かめる。
    """
    seen: Counter = Counter()
    keys = []
    for row, _, _ in arranged:
        name = _key(row["name"])
        keys.append((name, seen[name]))
        seen[name] += 1
    if len(other) != len(keys):
        raise ValueError(f"{what}: 町丁目の行の数が総数のシートと違います: {len(other)} {len(keys)}")
    left_total = [k for k in keys if k not in other]
    left_other = [k for k in other if k not in set(keys)]
    pairs = dict(zip(left_total, left_other, strict=True))
    for k, o in pairs.items():
        logger.warning(f"  {what}: 総数のシートの「{k[0]}」を「{o[0]}」の行と対応させます（名前の誤字）")
    return [other[pairs.get(k, k)] for k in keys]


_PARENT_SUFFIX = "(大字計)"


def _parent_name(name: str) -> str | None:
    """「芋沢(大字計)」の親の名前（芋沢）。大字計の行でなければ None。"""
    match = re.fullmatch(r"(.+)\(大字計\)\.?", name)
    return match.group(1) if match else None


def _arrange(towns: list[dict]) -> list[tuple[dict, str, str]]:
    """町丁目の行を (行, 行の区分, 町丁目の名前) にして、大字計の行（親）の次に小字の行（子）が並ぶ順にする。

    原典は、小字の行の後に「芋沢（大字計）」の行が並ぶ（小字の行の間に別の町の行が入る年も、親の後ろに子が来る年もある）。
    親の名前に「字」を付けた名前から始まる行（芋沢字○○）が子。「ヶ」と「ケ」、「鈎」と「鉤」は同じ字として比べる。
    """
    parents = {_key(t["name"]): t for t in towns if _parent_name(t["name"]) is not None}
    children: dict[str, list[dict]] = {p: [] for p in parents}
    rest: list[dict] = []
    for town in towns:
        if _parent_name(town["name"]) is not None:
            rest.append(town)
            continue
        owner = next((p for p in parents if _key(town["name"]).startswith(p + "字")), None)
        if owner is None:
            rest.append(town)
        else:
            children[owner].append(town)
    out: list[tuple[dict, str, str]] = []
    for town in rest:
        parent = _parent_name(town["name"])
        if parent is None:
            out.append((town, ROW_TOWN, town["name"]))
            continue
        # 同じ区に「蒲町」の行と「蒲町（大字計）」の行が別にあるときは、行の名前を一意にするため（大字計）を残す
        same = sum(1 for t in towns if _key(t["name"]) == _key(parent))
        out.append((town, ROW_TOWN, f"{parent}{_PARENT_SUFFIX}" if same > 1 else parent))
        out.extend((child, ROW_SUB, child["name"]) for child in children[_key(town["name"])])
    return out


def _parse_workbook(sheets: list[tuple[str, list[list]]], url: str, expected: date, what: str) -> tuple[date, list[dict]]:
    """1 つの Excel（1 時点）を標準キーの行にする。(日付, 行のリスト)。

    日付は、各シートの先頭付近の「○年○月○日現在」のうち最も多いもの。リンクの日付（expected）と違えばエラー。
    行の順番は、市、区ごとに（区、町丁目と、その下の字）。
    """
    if not sheets:
        raise ValueError(f"{what}: シートがありません")
    dates = [d for _, rows in sheets if (d := _sheet_date(rows)) is not None]
    as_of = Counter(dates).most_common(1)[0][0] if dates else None
    if as_of != expected:
        raise ValueError(f"{what}: 時点が {as_of} で、リンクの {expected} と違います")
    if len(set(dates)) > 1:
        logger.warning(f"  {what}: シートによって日付が違います（最も多い {as_of} を使います）: {dict(Counter(dates))}")

    overview = _parse_overview(sheets[0][1], f"{what} {sheets[0][0]}")
    by_ward: dict[str, dict[str, tuple[list[dict], dict, list]]] = {}
    for name, rows in sheets[1:]:
        if not rows:
            continue
        ward, kind = _sheet_ward(name)
        if kind in by_ward.setdefault(ward, {}):
            raise ValueError(f"{what}: {ward} の {kind} のシートが重複します: {name!r}")
        by_ward[ward][kind] = _parse_ward_sheet(rows, ward, f"{what} {name}")
    if set(by_ward) != set(WARD_CODES) or any(set(kinds) != {"total", "male", "female"} for kinds in by_ward.values()):
        raise ValueError(f"{what}: 5 区の 総数・男・女 のシートがそろいません: { {w: sorted(k) for w, k in by_ward.items()} }")

    records: list[dict] = []
    order = 0

    def overview_record(area: str, row_type: str, code: str) -> dict:
        nonlocal order
        order += 1
        total, male, female = (overview[(area, k)] for k in ("total", "male", "female"))
        return _record(order, code, area, row_type, None, total["household"], total["labels"],
                       total["values"], male["values"], female["values"], url)

    records.append(overview_record(CITY_NAME, ROW_CITY, CITY_CODE))
    labels = overview[(CITY_NAME, "total")]["labels"]
    for ward, code in WARD_CODES.items():
        ward_record = overview_record(ward, ROW_WARD, code)
        records.append(ward_record)
        towns = {kind: by_ward[ward][kind][0] for kind in ("total", "male", "female")}
        totals = {kind: by_ward[ward][kind][1] for kind in ("total", "male", "female")}
        # 区の合計の行は、先頭のシートの区の行と同じ（区のシートの合計の行の読み違いを防ぐ）
        for kind in ("total", "male", "female"):
            if totals[kind]["values"] != overview[(ward, kind)]["values"]:
                raise ValueError(f"{what}: {ward} の {kind} の合計の行が、先頭のシートの区の行と違います")
        if totals["total"]["household"] != overview[(ward, "total")]["household"]:
            raise ValueError(f"{what}: {ward} の世帯数の合計の行が、先頭のシートの区の行と違います")
        if any(by_ward[ward][kind][2] != labels for kind in ("total", "male", "female")):
            raise ValueError(f"{what}: {ward} の年齢階級が先頭のシートと違います")
        arranged = _arrange(towns["total"])
        sexes = {kind: _match(arranged, _by_name(towns[kind]), f"{what} {ward} {kind}") for kind in ("male", "female")}
        for (row, row_type, street), male, female in zip(arranged, sexes["male"], sexes["female"], strict=True):
            bad = [i for i, (a, m, f) in enumerate(zip(row["values"], male["values"], female["values"], strict=True))
                   if None not in (a, m, f) and a != m + f]
            if bad:
                logger.warning(f"  {what}: {ward} {street} の総数・男・女の和が合わない値が {len(bad)} 個あります（最初は {'総数' if bad[0] == 0 else str(bad[0] - 1) + '番目の階級'}）")
            order += 1
            records.append(
                _record(order, code, ward, row_type, street, row["household"], labels,
                        row["values"], male["values"], female["values"], url)
            )
    return as_of, records


# ---- 取得 ----


def _fetch(cache: Path, url: str, refresh: bool) -> tuple[Path, str]:
    """資料を cache に置いて (パス, 状態) を返す。取得済みで refresh でなければ再取得しない。"""
    path = cache / url.rsplit("/", 1)[-1]
    if path.exists() and not refresh:
        return path, "cached"
    data = _get(url)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path, "downloaded"


def download_town_population(dest_dir: str) -> None:
    """ページから取り込む時点の Excel を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "xlsx"
    cache.mkdir(parents=True, exist_ok=True)

    pages = _links(_get(PAGE_URL).decode("utf-8"), PAGE_URL)
    selected = _select_points(pages)
    refresh_from = date(max(selected).year - REFRESH_YEARS + 1, 1, 1)
    logger.info(f"  as_of: {min(selected)} - {max(selected)} ({len(selected)} dates of {len(pages)} published)")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    town_lines = []
    age_lines = []
    for expected, url in selected.items():
        path, status = _fetch(cache, url, expected >= refresh_from)
        as_of, records = _parse_workbook(_sheets(path), url, expected, path.name)
        for r in records:
            town = {"year": str(as_of.year), "as_of_date": as_of.isoformat(), **{k: r[k] for k in _TOWN_KEYS}}
            town_lines.append(json.dumps(town, ensure_ascii=False))
            age = {"as_of_date": as_of.isoformat(), **{k: r[k] for k in _AGE_KEYS}}
            age_lines.append(json.dumps(age, ensure_ascii=False))
        entries.append({"as_of_date": as_of.isoformat(), "url": url, "fetched_at": fetched_at, "status": status, "row_count": len(records)})
        logger.info(f"  {as_of}: {len(records)} rows ({status})")

    (dest / _TOWN_FILENAME).write_text("\n".join(town_lines) + "\n", encoding="utf-8")
    (dest / _AGE_FILENAME).write_text("\n".join(age_lines) + "\n", encoding="utf-8")
    (dest / _SOURCE_FILENAME).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    logger.info(f"  town_population: {len(town_lines)} rows / {len(entries)} dates")


_TOWN_KEYS = (
    "row_order", "city_code", "city_and_county", "row_type", "street_address",
    "household_total", "population_total", "population_male", "population_female", "source_url",
)
_AGE_KEYS = (
    "row_order", "city_code", "city_and_county", "row_type", "street_address", "source_url",
    "age_group", "age_from", "age_to", "age_total", "age_male", "age_female",
)
