"""神戸市「住民基本台帳に基づく人口（町丁目別・年齢別）」の Excel を取得して NDJSON にする。

神戸市のページ（ページ ID 11527）の「12月末」の Excel を、2001 年から最新年まで取り込む。最新年に 12 月末がまだ無いときは、
その年の最新の月末も 1 時点として取り込む。区分は年代で変わる。

- 2001〜2008 年: 5 歳階級（80 歳以上まで）、町丁目の行だけ。区・支所の合計の行は無い
- 2009〜2011 年: 5 歳階級。町丁目のシートのほかに、区別・男女別・5 歳階級別の「全市」のシートがある
- 2012 年以降: 1 歳階級（100 歳以上まで）。行政区別のシート（市・区・本区・支所・出張所の合計、男女別）と、
  町丁目のシートがある

列は見出しの文字で決める。1 つの時点は、町丁目の行（世帯数・男・女・合計・年齢）と、区の合計などの行にして、
town_population.ndjson（世帯数と人口）と town_population_by_age.ndjson（年齢階級を配列にした行）に書く。
年齢階級の配列は dbt の raw で縦に展開する。型変換は dbt 側で行う。

公開済みの時点にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い時点は取得済みのファイルを使う。

出典: 神戸市「住民基本台帳に基づく人口（町丁目別・年齢別）」
https://www.city.kobe.lg.jp/a47946/shise/toke/toukei/jinkou/juukijinkou.html
利用条件: 神戸市ウェブサイト利用規約（商用利用可。出典の記載と、加工したことの記載が条件）
https://www.city.kobe.lg.jp/a57337/homepage/rule.html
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
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

BASE_URL = "https://www.city.kobe.lg.jp"
PAGE_URL = f"{BASE_URL}/a47946/shise/toke/toukei/jinkou/juukijinkou.html"

# 取り込む最初の年。これより前（1994〜2000 年）の資料は、年齢のない総人口だけのスキャン画像の PDF で、取り込まない
FIRST_YEAR = 2001

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.3

CITY_CODE = "28100"
CITY_NAME = "神戸市"

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "東灘区": "28101",
    "灘区": "28102",
    "兵庫区": "28105",
    "長田区": "28106",
    "須磨区": "28107",
    "垂水区": "28108",
    "北区": "28109",
    "中央区": "28110",
    "西区": "28111",
}

# 5 歳階級の年に、区のシートとは別のシートになっている支所（須磨区の北須磨支所）のシートの名前 -> 区
BRANCH_SHEETS = {"北須磨": "須磨区", "北須磨支所": "須磨区"}

# 行の区分
ROW_CITY = "市"
ROW_WARD = "区"
ROW_MAIN = "本区"
ROW_BRANCH = "支所・出張所"
ROW_TOWN = "町丁目"

_SOURCE_FILENAME = "source.ndjson"
_TOWN_FILENAME = "town_population.ndjson"
_AGE_FILENAME = "town_population_by_age.ndjson"

# 年齢階級の見出し。「0～4歳」「80歳以上」（5 歳階級）、「0歳」「100歳以上」（1 歳階級）
_AGE_RE = re.compile(r"^(?:人口_)?(\d+)(?:[~～〜](\d+))?歳(以上)?$")

_ERAS = {"昭和": 1925, "平成": 1988, "令和": 2018}
_ERA_DATE_RE = re.compile(r"(昭和|平成|令和)(元|\d+)年(\d+)月(\d+)")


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
    """全角を半角にそろえ、空白をすべて除く（「魚崎北町１丁目    」「北　区」を比べられる形にする）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _number(value) -> int | None:
    """数値のセルを整数にする。空欄と、原典が秘匿する町に付く「↑」は None。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return int(value)
    text = _clean(value).replace(",", "")
    if text in ("", "↑"):
        return None
    if not re.fullmatch(r"-?\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return int(float(text))


def _era_date(text: str) -> date:
    """「平成１３年１２月３１日現在」「令和元年12月31日現在」「平成18年12月31現在」の日付。"""
    match = _ERA_DATE_RE.search(unicodedata.normalize("NFKC", text))
    if not match:
        raise ValueError(f"日付が読めません: {text!r}")
    era, year, month, day = match.groups()
    return date(_ERAS[era] + (1 if year == "元" else int(year)), int(month), int(day))


def _age_group(label: str) -> tuple[str, int, int | None] | None:
    """年齢階級の見出しを (age_group, age_from, age_to) にする。階級でない見出し（「再_65歳以上」「再掲65歳～」）は None。

    age_group は「0～4歳」（全角の「～」）、「0歳」、「100歳以上」の形。
    """
    match = _AGE_RE.match(_clean(label))
    if not match:
        return None
    low, high, over = match.groups()
    if over:
        return f"{int(low)}歳以上", int(low), None
    if high:
        return f"{int(low)}～{int(high)}歳", int(low), int(high)
    return f"{int(low)}歳", int(low), int(low)


# ---- Excel の読み取り ----


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す。.xls は xlrd、.xlsx は openpyxl で読む。"""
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


def _header(rows: list[list], key: str) -> tuple[int, dict[str, int]]:
    """見出しの行（key の文字がある行）の番号と、見出しの文字から列を引く辞書（重複は先の列）。"""
    for index, row in enumerate(rows[:6]):
        cells = [_clean(cell) for cell in row]
        if key in cells:
            columns: dict[str, int] = {}
            for j, cell in enumerate(cells):
                if cell and cell not in columns:
                    columns[cell] = j
            return index, columns
    raise ValueError(f"見出しの行（{key}）が見つかりません")


def _age_columns(columns: dict[str, int]) -> list[tuple[int, tuple[str, int, int | None]]]:
    """見出しの辞書から、年齢階級の列を左から順に (列, (age_group, age_from, age_to)) にする。"""
    found = [(j, _age_group(name)) for name, j in columns.items()]
    return sorted((j, g) for j, g in found if g is not None)


def _title(rows: list[list]) -> str:
    """シートの先頭行の文字（複数のセルに分かれている年もあるので連結する）。"""
    return " ".join(str(cell) for cell in rows[0] if cell not in ("", None))


def _sheet_ward(rows: list[list]) -> str:
    """5 歳階級の年の町丁目のシートの区名。2 行目の「東灘区（日本人＋外国人）」「北須磨支所（…）」から決める。"""
    label = _clean(re.split(r"[(（]", unicodedata.normalize("NFKC", str(rows[1][0])))[0])
    ward = BRANCH_SHEETS.get(label, label)
    if ward not in WARD_CODES:
        raise ValueError(f"区のシートとして読めません: {rows[1][0]!r}")
    return ward


def _town_rows(rows: list[list], ward: str | None) -> tuple[list[dict], list[tuple[str, int, int | None]]]:
    """町丁目のシートの行を、{name, household, male, female, total, ages, ward, unit} にする。

    5 歳階級の年は、シートごとに区が決まっている（ward を渡す）。1 歳階級の年は、行の「区コード」で区を決める。
    先頭の「＊全市計＊」「＊西区計＊」のような合計の行は読まない（区・支所の合計は行政区別のシートから取る）。
    """
    head, columns = _header(rows, "町名")
    ages = _age_columns(columns)
    labels = [g for _, g in ages]
    need = ("世帯数", "男", "女", "合計")
    if any(name not in columns for name in need):
        raise ValueError(f"見出しに必要な列がありません: {sorted(columns)}")
    code_columns = columns.get("区コード")
    out = []
    for row in rows[head + 1 :]:
        row = list(row) + [None] * (max(columns.values()) + 1 - len(row))
        name = _clean(row[columns["町名"]])
        unit = _clean(row[columns["区・支所"]]) if "区・支所" in columns else None
        if not name or (unit or "").startswith("*"):
            continue
        row_ward = ward
        if code_columns is not None:
            code = str(_number(row[code_columns]))
            row_ward = next((w for w, c in WARD_CODES.items() if c == code), None)
            if row_ward is None:
                raise ValueError(f"区コードが読めません: {row[code_columns]!r}")
        out.append(
            {
                "name": name,
                "household": _number(row[columns["世帯数"]]),
                "male": _number(row[columns["男"]]),
                "female": _number(row[columns["女"]]),
                "total": _number(row[columns["合計"]]),
                "ages": [_number(row[j]) for j, _ in ages],
                "ward": row_ward,
                "unit": unit,
            }
        )
    return out, labels


def _parse_overview_1year(rows: list[list]) -> list[dict]:
    """2012 年以降の行政区別のシート（神戸市）。区・支所ごとの 世帯数・総数・年齢階級（合計・男・女の 3 行）。

    返す行は {ward, unit, household, ages(合計), male(男の配列), female(女の配列), labels}。
    """
    head, columns = _header(rows, "性別")
    total_col = columns.get("総数", columns.get("人口_総数"))
    ages = _age_columns(columns)
    labels = [("総数", None, None)] + [g for _, g in ages]
    units: dict[tuple[str, str], dict] = {}
    for row in rows[head + 1 :]:
        row = list(row) + [None] * (max(columns.values()) + 1 - len(row))
        ward, unit, sex = (_clean(row[columns[k]]) for k in ("区名", "支所・出張所", "性別"))
        if not ward:
            continue
        values = [_number(row[total_col])] + [_number(row[j]) for j, _ in ages]
        entry = units.setdefault((ward, unit), {"ward": ward, "unit": unit, "labels": labels})
        if sex == "*合計*":
            entry["household"] = _number(row[columns["世帯数"]])
            entry["total"] = values
        elif sex == "男":
            entry["male"] = values
        elif sex == "女":
            entry["female"] = values
        else:
            raise ValueError(f"性別が読めません: {row[columns['性別']]!r}")
    for entry in units.values():
        if not all(k in entry for k in ("household", "total", "male", "female")):
            raise ValueError(f"合計・男・女の行がそろいません: {entry['ward']} {entry['unit']}")
    return list(units.values())


def _parse_overview_5year(rows: list[list]) -> list[dict]:
    """2009〜2011 年の「全市」のシート。列が 全市・9 区・（再掲）北須磨 で、行が 世帯数、人口総数と年齢階級、男と年齢階級、女と年齢階級。

    返す行は _parse_overview_1year と同じ形。「（再掲）北須磨」の列は須磨区の内数で、北須磨支所の行にする。
    年齢階級の後ろに続く「（再掲）0～14歳・15～64歳・65歳以上」の行は、階級の和ではないので読まない。
    """
    start = next(i for i, row in enumerate(rows[:8]) if {"全市", "東灘区"} <= {_clean(c) for c in row})
    header = [_clean(c) for c in rows[start]]
    columns = {name: j for j, name in enumerate(header) if name}
    by_unit: dict[tuple[str, str], int] = {}
    for name in ("全市", *WARD_CODES):
        if name not in columns:
            raise ValueError(f"全市のシートに {name} の列がありません: {header}")
        by_unit[(name, "*合計*")] = columns[name]
    by_unit[("須磨区", "北須磨支所")] = next(j for j, name in enumerate(header) if name == "(再掲)")
    if "北須磨" not in _clean(" ".join(str(c) for c in rows[start + 1])):
        raise ValueError(f"（再掲）の列が北須磨ではありません: {rows[start + 1]!r}")

    labels: list[tuple[str, int | None, int | None]] = [("総数", None, None)]
    values: dict[str, dict[tuple[str, str], list]] = {}
    household: dict[tuple[str, str], int | None] = {}
    section = None
    reading_ages = False
    for row in rows[start + 2 :]:
        label = _clean(row[0]) if row else ""
        if label == "世帯数":
            household = {k: _number(row[j]) for k, j in by_unit.items()}
        elif label in ("人口総数", "男", "女"):
            section = {"人口総数": "total", "男": "male", "女": "female"}[label]
            values[section] = {k: [_number(row[j])] for k, j in by_unit.items()}
            reading_ages = True
        elif label.startswith("(再掲)"):
            reading_ages = False
        elif reading_ages and section and _age_group(label):
            group = _age_group(label)
            for k, j in by_unit.items():
                values[section][k].append(_number(row[j]))
            if section == "total":
                labels.append(group)
    if set(values) != {"total", "male", "female"} or not household:
        raise ValueError("全市のシートに 世帯数・人口総数・男・女 の区画がそろいません")
    return [
        {
            "ward": ward,
            "unit": unit,
            "household": household[(ward, unit)],
            "labels": labels,
            "total": values["total"][(ward, unit)],
            "male": values["male"][(ward, unit)],
            "female": values["female"][(ward, unit)],
        }
        for ward, unit in by_unit
    ]


# ---- 1 時点の組み立て ----


def _record(order, code, city_name, row_type, street, household, labels, ages, sexes, url) -> dict:
    """標準キーの行。ages は (総数 + 年齢階級の人口, 男, 女)。男女別の階級が無い行（町丁目）は男と女が None。
    sexes は (男の人口, 女の人口)。"""
    total, male, female = ages
    return {
        "row_order": order,
        "city_code": code,
        "city_and_county": city_name,
        "row_type": row_type,
        "street_address": street,
        "household_total": household,
        "population_total": total[0],
        "population_male": sexes[0],
        "population_female": sexes[1],
        "source_url": url,
        "age_group": [g[0] for g in labels],
        "age_from": [g[1] for g in labels],
        "age_to": [g[2] for g in labels],
        "age_total": total,
        "age_male": male or [None] * len(total),
        "age_female": female or [None] * len(total),
    }


def _overview_records(entries: list[dict], url: str, start: int) -> list[dict]:
    """行政区別の行（市・区・本区・支所）を標準キーの行にする。区に合計の行（＊合計＊）がある区は、本区と支所の行を別にする。"""
    units_by_ward: dict[str, list[str]] = {}
    for e in entries:
        units_by_ward.setdefault(e["ward"], []).append(e["unit"])
    records = []
    order = start
    for e in entries:
        ward, unit = e["ward"], e["unit"]
        if ward in ("全市", CITY_NAME):
            code, name, row_type, street = CITY_CODE, CITY_NAME, ROW_CITY, None
        elif ward in WARD_CODES:
            code, name = WARD_CODES[ward], ward
            if unit == "*合計*":
                row_type, street = ROW_WARD, None
            elif unit == "本区":
                has_total = "*合計*" in units_by_ward[ward]
                row_type, street = (ROW_MAIN, "本区") if has_total else (ROW_WARD, None)
            else:
                row_type, street = ROW_BRANCH, unit
        else:
            raise ValueError(f"区として読めません: {ward!r}")
        order += 1
        records.append(
            _record(order, code, name, row_type, street, e["household"], e["labels"],
                    (e["total"], e["male"], e["female"]), (e["male"][0], e["female"][0]), url)
        )
    return records


def _parse_workbook(path: Path, url: str, expected: tuple[int, int]) -> tuple[date, list[dict]]:
    """1 つの Excel（1 時点）を標準キーの行にする。(日付, 行のリスト)。

    日付は各シートの先頭行の「○年○月○日現在」のうち最も多いもの。年月が expected（リンクの年月）と違えばエラー。
    行の順番は、行政区別の行（市、区、本区、支所・出張所）、町丁目の行（シートの順）。
    """
    overview_1year: list[dict] | None = None
    overview_5year: list[dict] | None = None
    town_sheets: list[list[list]] = []
    dates: list[date] = []
    for name, rows in _sheets(path):
        if not rows:
            continue
        dates.append(_era_date(_title(rows)))
        title = _title(rows)
        if "全市" in _clean(name) and "区別" in _clean(title):
            overview_5year = _parse_overview_5year(rows)
        elif _clean(name) == "神戸市":
            overview_1year = _parse_overview_1year(rows)
        else:
            town_sheets.append(rows)
    common = Counter(dates).most_common()
    as_of = common[0][0]
    if (as_of.year, as_of.month) != expected:
        raise ValueError(f"{path.name}: 時点が {as_of} で、リンクの年月 {expected} と違います")
    if len(common) > 1:
        logger.warning(f"  {path.name}: シートによって日付が違います（最も多い {as_of} を使います）: {dict(common)}")

    entries = overview_1year or overview_5year or []
    records = _overview_records(entries, url, 0)
    order = len(records)
    seen_wards = set()
    for rows in town_sheets:
        # 1 歳階級の年は、行の「区コード」で区が決まる。5 歳階級の年は、シートごとに区が決まっている
        has_ward_column = "区・支所" in [_clean(c) for c in rows[1]]
        towns, labels = _town_rows(rows, None if has_ward_column else _sheet_ward(rows))
        for t in towns:
            order += 1
            seen_wards.add(t["ward"])
            total = [t["total"]] + t["ages"]
            records.append(
                _record(order, WARD_CODES[t["ward"]], t["ward"], ROW_TOWN, t["name"], t["household"],
                        [("総数", None, None)] + labels, (total, None, None), (t["male"], t["female"]), url)
            )
    if seen_wards != set(WARD_CODES):
        raise ValueError(f"{path.name}: 9 区がそろいません: {sorted(seen_wards)}")
    return as_of, records


# ---- ページと取得 ----

_LINK_RE = re.compile(
    r'<h2[^>]*>(?P<h2>.*?)</h2>|<h3>(?P<year>\d{4})年</h3>|<a href="(?P<url>/documents/11527/[^"]+)"[^>]*>(?P<text>.*?)</a>',
    re.DOTALL,
)


def _links(html: str) -> list[tuple[int, int, str]]:
    """ページの資料のリンクを (年, 月, 絶対 URL) にする。

    月別の節は「2026年」の見出しの下に「1月」…のリンク、年別の節は「2008年」のリンク（12月末）が並ぶ。
    1995 年の「1月末」は 12 月末の資料ではないので除く。
    """
    start = html.find("ここから本文です")
    year = None
    out = []
    for match in _LINK_RE.finditer(html[max(start, 0) :]):
        if match.group("year"):
            year = int(match.group("year"))
        elif match.group("url"):
            text = re.sub(r"<[^>]+>", "", match.group("text")).strip()
            url = BASE_URL + match.group("url")
            month_match = re.fullmatch(r"(\d+)月", text)
            if month_match:
                if year is None:
                    raise ValueError(f"年の見出しの前にリンクがあります: {text!r}")
                out.append((year, int(month_match.group(1)), url))
            elif re.fullmatch(r"\d{4}年", text):
                out.append((int(text[:4]), 12, url))
    return out


def _select(links: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """取り込む資料。FIRST_YEAR から最新年まで各年の 12 月末。最新年に 12 月末が無ければ、その年の最新の月末。

    スキャン画像の PDF（1994〜2000 年）は取り込まない。同じ年月のリンクが複数あれば、中身が違うので止める。
    """
    by_key: dict[tuple[int, int], str] = {}
    for year, month, url in links:
        if year < FIRST_YEAR:
            continue
        if (year, month) in by_key and by_key[(year, month)] != url:
            raise ValueError(f"{year}年{month}月のリンクが複数あります: {by_key[(year, month)]} {url}")
        by_key[(year, month)] = url
    if not by_key:
        raise RuntimeError("資料のリンクが見つかりません")
    last = max(year for year, _ in by_key)
    selected = []
    for year in range(FIRST_YEAR, last + 1):
        if (year, 12) in by_key:
            selected.append((year, 12, by_key[(year, 12)]))
        elif year == last:
            month = max(m for y, m in by_key if y == year)
            selected.append((year, month, by_key[(year, month)]))
        else:
            raise ValueError(f"{year}年の12月末の資料がありません")
    return selected


def _fetch(cache: Path, year: int, month: int, url: str, refresh: bool) -> tuple[Path, str]:
    """資料を cache に置いて (パス, 状態) を返す。取得済みで refresh でなければ再取得しない。"""
    path = cache / f"{year}{month:02d}_{url.rsplit('/', 1)[-1]}"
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

    selected = _select(_links(_get(PAGE_URL).decode("utf-8")))
    refresh_from = selected[-1][0] - (REFRESH_YEARS - 1)
    logger.info(f"  as_of: {selected[0][0]}-{selected[0][1]:02d} - {selected[-1][0]}-{selected[-1][1]:02d} ({len(selected)} dates)")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    town_lines = []
    age_lines = []
    for year, month, url in selected:
        path, status = _fetch(cache, year, month, url, year >= refresh_from)
        as_of, records = _parse_workbook(path, url, (year, month))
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
