"""福岡市の公称町別の世帯数と人口（日本人の住民基本台帳）のダウンロード。

福岡市オープンデータ（BODIK、CC BY）の次の2つのデータセットを取り込む。

- 「住民基本台帳 日本人登録人口（公称町別） 男女別人口及び世帯数（年一括ファイル）」: 年ごとの Excel に
  毎月末の世帯数と男女別人口がある（2001年4月から2023年12月）。2001〜2003年は月ごとのシート、2004年以降は区ごとのシートに
  12か月分が横に並ぶ。区の合計の行と、公称町（町丁字）の行を取り込む。
- 「登録人口（日本人・公称町別・男女別・5歳階級別）」（自治体標準オープンデータセット）: 年ごとの CSV に
  9月末の世帯数・男女別人口・5歳階級別人口がある（2004年から）。年齢別の表はこの CSV を取り込む。
- 「住民基本台帳 日本人登録人口（公称町別）男女別・年齢別人口及び世帯数（各年９月ファイル）」: 年ごとの Excel に
  9月末の世帯数・男女別人口・5歳階級別人口がある（1996年から）。上の CSV が無い 1996〜2003年の年齢別の表に取り込む。
  この Excel は町丁が横に3列（総数・男・女）ずつ並び、年齢の階級が縦に並ぶ。

男女別人口と世帯数の表は、月末の Excel に無い時点（2001年4月より前の9月末と、Excel が終わった後の9月末）だけを、
年齢別の Excel と CSV から足す。

CSV に区の合計の行は無い。型変換は dbt 側で行う。

公開済みの年にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、それより古い年は取得済みのファイルを使う。

データソース: 福岡市 オープンデータ（BODIK）
https://data.bodik.jp/organization/401307
"""

import csv
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

PACKAGE_API = "https://data.bodik.jp/api/3/action/package_show?id="

# 男女別人口及び世帯数（年一括ファイル）と、男女別・5歳階級別（自治体標準オープンデータセット）
MONTHLY_PACKAGE = "401307_tourokujinkoukousyoutyou3"
AGE_PACKAGE = "401307_ftoshiken_jinkou"
# 男女別・年齢別人口及び世帯数（各年9月、Excel）。CSV が始まる前の年（1996〜2003年）だけ使う
AGE_XLS_PACKAGE = "401307_tourokujinkoukousyoutyou4"

# 取り込むのは商用利用と再配布が許諾された CC BY のデータセットだけ。CKAN の license_id が変わったら止める
LICENSE_ID = "cc-by"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 月の見出しの年がファイルの年と違っていても読み替える列の数の上限
MAX_YEAR_TYPOS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.5

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "東区": "40131",
    "博多区": "40132",
    "中央区": "40133",
    "南区": "40134",
    "城南区": "40135",
    "早良区": "40136",
    "西区": "40137",
}

ROW_WARD, ROW_TOWN = "区", "町丁"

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

# 5歳階級（0～4歳 の形。波ダッシュは全角）と、年齢の下限・上限（上限なしは None）。CSV の見出しは「0-4歳の男性」のように半角のハイフン。
# 2024年以降の CSV の「85歳以上」は100歳以上を含まないので使わず、85〜89・90〜94・95〜99・100歳以上の4階級で持つ
AGE_GROUPS = [
    ("0～4歳", 0, 4),
    ("5～9歳", 5, 9),
    ("10～14歳", 10, 14),
    ("15～19歳", 15, 19),
    ("20～24歳", 20, 24),
    ("25～29歳", 25, 29),
    ("30～34歳", 30, 34),
    ("35～39歳", 35, 39),
    ("40～44歳", 40, 44),
    ("45～49歳", 45, 49),
    ("50～54歳", 50, 54),
    ("55～59歳", 55, 59),
    ("60～64歳", 60, 64),
    ("65～69歳", 65, 69),
    ("70～74歳", 70, 74),
    ("75～79歳", 75, 79),
    ("80～84歳", 80, 84),
    ("85～89歳", 85, 89),
    ("90～94歳", 90, 94),
    ("95～99歳", 95, 99),
    ("100歳以上", 100, None),
]

# 年齢別の表で、公称町の全年齢の合計の行の階級
TOTAL_LABEL = "総数"

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


def _context() -> ssl.SSLContext | None:
    """福岡市のサイト（www.city.fukuoka.lg.jp）の証明書は、ルートの GlobalSign Root R46 が既定のストアに無い環境で検証に失敗する。
    certifi があれば、その CA で検証する。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120, context=_context()) as resp:
        return resp.read()


def _resources(package_id: str) -> list[dict]:
    """CKAN のデータセットから、データのファイル（XLS・XLSX・CSV）の名前と URL を返す。ライセンスが CC BY でなければ止める。"""
    package = json.loads(_get(PACKAGE_API + package_id))["result"]
    if package["license_id"] != LICENSE_ID:
        raise RuntimeError(f"{package_id}: ライセンスが {package['license_id']} です（{LICENSE_ID} だけ取り込みます）")
    return [
        {"name": r["name"], "url": r["url"], "format": r["format"].upper()}
        for r in package["resources"]
        if r["format"].upper() in ("XLS", "XLSX", "CSV")
    ]


def _resource_year(name: str) -> int:
    """リソース名（令和5年（2023年）１月末～12月末、平成30年9月末現在など）の西暦。"""
    name = unicodedata.normalize("NFKC", name)
    found = re.search(r"\((\d{4})年\)", name)
    if found:
        return int(found.group(1))
    found = re.match(r"(令和|平成)(元|\d+)年", name)
    if not found:
        raise ValueError(f"年を読めないリソース名です: {name!r}")
    era, number = found.groups()
    return _ERA_START[era] + (1 if number == "元" else int(number))


def _clean(value) -> str:
    """セルの文字列。空白（全角を含む）をすべて除く。"""
    if value is None:
        return ""
    return re.sub(r"[\s\u3000]+", "", str(value))


def _number(value) -> str:
    """数値のセルを文字列にする。空欄と「-」は空文字（dbt 側で NULL）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        raise ValueError(f"数値のセルが真偽値です: {value!r}")
    if isinstance(value, (int, float)):
        if float(value) != int(value):
            raise ValueError(f"整数でない数値です: {value!r}")
        return str(int(value))
    text = unicodedata.normalize("NFKC", str(value)).replace(",", "").strip()
    if text in ("", "-", "－", "‐", "―"):
        return ""
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return text


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _month_end(year: int, month: int) -> date:
    first = date(year + month // 12, month % 12 + 1, 1)
    return first - timedelta(days=1)


def _serial_date(value: float) -> date:
    """Excel のシリアル値（1900年方式）の日付。"""
    return date(1899, 12, 30) + timedelta(days=int(value))


def _label_date(value) -> date:
    """月ごとの見出し（シリアル値、「平成16年1月31日現在」、「平成20年1月末」、「令和5年1月末現在」）の日付。"""
    if _is_number(value):
        return _serial_date(value)
    text = unicodedata.normalize("NFKC", _clean(value))
    found = re.match(r"(令和|平成)(元|\d+)年(\d+)月(?:(\d+)日|末)", text)
    if not found:
        raise ValueError(f"日付を読めない見出しです: {value!r}")
    era, number, month, day = found.groups()
    year = _ERA_START[era] + (1 if number == "元" else int(number))
    return date(year, int(month), int(day)) if day else _month_end(year, int(month))


def _record(as_of: date, ward: str, row_type: str, town: str, values: list, url: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": 0,
        "city_code": WARD_CODES[ward],
        "city_and_county": ward,
        "row_type": row_type,
        "street_address": town,
        "household_total": _number(values[0]),
        "population_total": _number(values[1]),
        "population_male": _number(values[2]),
        "population_female": _number(values[3]),
        "source_url": url,
    }


def _ward_name(text: str) -> str | None:
    """「**  東　区」「東　区　計」「東区計」などの区の名前（区でなければ None）。"""
    name = _clean(text).lstrip("*")
    name = name.removesuffix("計")
    return name if name in WARD_CODES else None


def _skipped(name: str) -> bool:
    """区の合計の下の「(うち 入部出張所管内)」、全市の合計、表の下の注記（※…）の行。"""
    return name.startswith(("(", "（", "※")) or name in ("全市計", "全市")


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


def _household_header(rows: list[list]) -> tuple[int, list[int]]:
    """見出しの行（「世帯数」のある行）の番号と、そこに並ぶ「世帯数」の列。

    「世帯数」の右に 総数・男・女 が続く（人口の見出しの下の行）。月が横に並ぶ年は「世帯数」が12列ある。
    """
    for index, row in enumerate(rows[:10]):
        columns = [j for j, cell in enumerate(row) if _clean(cell) == "世帯数"]
        if not columns:
            continue
        for j in columns:
            for below in rows[index + 1 : index + 3]:
                cells = [_clean(below[j + k]) if j + k < len(below) else "" for k in range(4)]
                if cells[1:4] == ["総数", "男", "女"]:
                    break
            else:
                raise ValueError(f"世帯数の右が 総数・男・女 ではありません（{j} 列）")
        return index, columns
    raise ValueError("世帯数の見出しが見つかりません")


def _parse_month_sheet(rows: list[list], as_of: date, url: str) -> list[tuple[str, str, str, list]]:
    """2001〜2003年の1か月のシート（全市・区・町丁字が縦に並ぶ）を (区, 行の区分, 町丁, 値4つ) のリストにする。

    2001・2002年は名前が1列目に、区の行は「**  東　区」。2003年は区の名前の列と町丁字の列が分かれ、区の行は「東　区　計」。
    シートの下に区ごとの合計の一覧が付くので、「区分」の行から下は読まない。
    """
    header, columns = _household_header(rows)
    if len(columns) != 1:
        raise ValueError(f"{as_of}: 世帯数の列が {len(columns)} 列あります")
    h = columns[0]
    out = []
    ward = ""
    seen = set()
    for row in rows[header + 2 :]:
        row = list(row) + [None] * (h + 4 - len(row))
        names = [_clean(cell) for cell in row[:h]]
        if "区分" in names:
            break
        name = next((n for n in reversed(names) if n), "")
        if not name or _skipped(name):
            continue
        values = row[h : h + 4]
        found = _ward_name(name)
        if found:
            if found in seen:
                raise ValueError(f"{as_of}: {found} の合計行が2行あります")
            seen.add(found)
            ward = found
            out.append((ward, ROW_WARD, "", values))
            continue
        if not ward:
            raise ValueError(f"{as_of}: 区の行より前に {name!r} の行があります")
        if h > 1 and names[0] and names[0] != ward:
            raise ValueError(f"{as_of}: {name!r} の行の区が {names[0]!r} で、{ward} の中にありません")
        if not any(_is_number(v) for v in values):
            raise ValueError(f"{as_of}: {ward} {name!r} の行に数値がありません: {values}")
        out.append((ward, ROW_TOWN, name, values))
    if seen != set(WARD_CODES):
        raise ValueError(f"{as_of}: 区がそろいません: {sorted(seen)}")
    return out


def _parse_ward_sheet(rows: list[list], ward: str, year: int) -> dict[date, list[tuple[str, str, str, list]]]:
    """2004年以降の1区のシート（12か月が4列ずつ横に並ぶ）を 月末の日付 -> (区, 行の区分, 町丁, 値4つ) のリストにする。"""
    header, columns = _household_header(rows)
    if len(columns) != 12:
        raise ValueError(f"{year} {ward}: 月の列が {len(columns)} 組あります")
    dates = []
    for j in columns:
        label = next((rows[i][j] for i in range(header - 1, -1, -1) if j < len(rows[i]) and _clean(rows[i][j])), None)
        dates.append(_label_date(label))
    # 月は左から1〜12月。見出しの月（と月末の日）が違えば止める。
    # 見出しの年の誤記は読み替える（2006年の中央区の5月の見出しは2005年になっている）が、MAX_YEAR_TYPOS 列までにする。
    # 多くの列の年がファイルの年と違うのは、別の年のファイルを取り違えたとき
    expected = [_month_end(year, month) for month in range(1, 13)]
    if [(d.month, d.day) for d in dates] != [(d.month, d.day) for d in expected]:
        raise ValueError(f"{year} {ward}: 月の見出しが1〜12月末ではありません: {dates}")
    typos = [d for d in dates if d.year != year]
    if len(typos) > MAX_YEAR_TYPOS:
        raise ValueError(f"{year} {ward}: {len(typos)} 列の見出しの年がファイルの年と違います: {dates}")
    dates = expected

    out: dict[date, list] = {d: [] for d in dates}
    seen_ward = False
    for row in rows[header + 2 :]:
        name = _clean(row[0]) if row else ""
        if not name or _skipped(name):
            continue
        row = list(row) + [None] * (columns[-1] + 4 - len(row))
        if _ward_name(name) == ward and not seen_ward:
            seen_ward = True
            kind, town = ROW_WARD, ""
        elif _ward_name(name):
            raise ValueError(f"{year} {ward}: 区の行が {name!r} です")
        else:
            if not seen_ward:
                raise ValueError(f"{year} {ward}: 区の行より前に {name!r} の行があります")
            kind, town = ROW_TOWN, name
        for d, j in zip(dates, columns):
            values = row[j : j + 4]
            if kind == ROW_WARD and not all(_is_number(v) for v in values):
                raise ValueError(f"{year} {ward}: 区の行の {d} に数値がありません: {values}")
            if kind == ROW_TOWN and not any(_is_number(v) or _clean(v) for v in values):
                continue  # その月にまだ無い町（町名変更で後から増える）は空欄
            out[d].append((ward, kind, town, values))
    if not seen_ward:
        raise ValueError(f"{year} {ward}: 区の行がありません")
    return out


def _parse_monthly(path: Path, year: int, url: str) -> dict[date, list[dict]]:
    """1年分の Excel を 月末の日付 -> 標準キーの行（row_order は後で付ける）にする。"""
    sheets = list(_sheets(path))
    by_date: dict[date, list[tuple]] = {}
    if [_clean(name) for name, _ in sheets][0] in WARD_CODES:
        wards = []
        for name, rows in sheets:
            ward = _clean(name)
            if ward not in WARD_CODES:
                raise ValueError(f"{year}: 区として読めないシート名です: {name!r}")
            wards.append(ward)
            for d, items in _parse_ward_sheet(rows, ward, year).items():
                by_date.setdefault(d, []).extend(items)
        if wards != list(WARD_CODES):
            raise ValueError(f"{year}: 7区がそろいません: {wards}")
    else:
        for name, rows in sheets:
            header, columns = _household_header(rows)
            serial = next((c for r in rows[:header] for c in r if _is_number(c)), None)
            if serial is None:
                raise ValueError(f"{year} {name!r}: 日付の見出しがありません")
            as_of = _serial_date(serial)
            if as_of != _month_end(as_of.year, as_of.month) or as_of.year != year or as_of in by_date:
                raise ValueError(f"{year} {name!r}: 月末でない日付、または重複した日付です: {as_of}")
            by_date[as_of] = _parse_month_sheet(rows, as_of, url)
    return {
        d: [_record(d, ward, kind, town, values, url) for ward, kind, town, values in items]
        for d, items in sorted(by_date.items())
    }


def _read_csv(path: Path) -> list[dict]:
    """BOM つき UTF-8 の CSV を行の辞書にする（改行が CR だけのファイルがある）。"""
    text = path.read_bytes().decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline=None)))


def _csv_date(value: str) -> date:
    found = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value.strip())
    if not found:
        raise ValueError(f"調査年月日を読めません: {value!r}")
    return date(*map(int, found.groups()))


def _split_region(name: str) -> tuple[str, str]:
    """地域名（「東区_箱崎１丁目」、2024年以降は「東区箱崎１丁目」）を (区, 町丁) にする。"""
    name = _clean(name)
    for ward in WARD_CODES:
        if name.startswith(ward):
            town = name[len(ward) :].lstrip("_")
            if town:
                return ward, town
    raise ValueError(f"区と町丁に分けられない地域名です: {name!r}")


def _age_cell(value: str) -> str:
    """年齢別のセル。秘匿（x）と空欄は空文字（dbt 側で NULL）。"""
    return "" if value.strip().lower() == "x" else _number(value)


def _age_record(as_of: date, ward: str, town: str, label: str, low: str, high: str,
                total: str, male: str, female: str, url: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": 0,
        "city_code": WARD_CODES[ward],
        "city_and_county": ward,
        "row_type": ROW_TOWN,
        "street_address": town,
        "age_group": label,
        "age_from": low,
        "age_to": high,
        "population_total": total,
        "population_male": male,
        "population_female": female,
        "source_url": url,
    }


def _parse_csv(path: Path, url: str) -> tuple[date, list[tuple], list[dict]]:
    """5歳階級別の CSV を (調査日, 世帯数・人口の行（区, 町丁, 値4つ）, 年齢別の行) にする。"""
    rows = _read_csv(path)
    if not rows:
        raise ValueError(f"{path.name}: 行がありません")
    dates = {_csv_date(r["調査年月日"]) for r in rows}
    if len(dates) != 1:
        raise ValueError(f"{path.name}: 調査年月日が複数あります: {sorted(dates)}")
    as_of = dates.pop()
    towns = []
    ages = []
    seen = set()
    for row in rows:
        ward, town = _split_region(row["地域名"])
        if (ward, town) in seen:
            raise ValueError(f"{path.name}: {ward}{town} が2行あります")
        seen.add((ward, town))
        towns.append((ward, ROW_TOWN, town, [row["世帯数"], row["総人口"], row["男性"], row["女性"]]))
        # 公称町の総数（階級の和の検査に使う）。年齢の下限・上限は空
        ages.append(
            _age_record(as_of, ward, town, TOTAL_LABEL, "", "", _number(row["総人口"]), _number(row["男性"]), _number(row["女性"]), url)
        )
        for label, low, high in AGE_GROUPS:
            header = label.replace("～", "-")
            male = _age_cell(row[f"{header}の男性"])
            female = _age_cell(row[f"{header}の女性"])
            both = str(int(male) + int(female)) if male and female else ""
            ages.append(
                _age_record(as_of, ward, town, label, str(low), "" if high is None else str(high), both, male, female, url)
            )
    return as_of, towns, ages


def _band_label(value) -> str:
    """年齢の階級の見出し（「0～4」「100歳以上」）を AGE_GROUPS の名前（0～4歳、100歳以上）にそろえる。"""
    text = unicodedata.normalize("NFKC", _clean(value)).replace("~", "～")
    return text if text.endswith("以上") else text + "歳"


def _parse_transposed(path: Path, year: int, url: str) -> tuple[date, list[tuple], list[dict]]:
    return _parse_transposed_sheets(list(_sheets(path)), year, url)


def _parse_transposed_sheets(sheets: list, year: int, url: str) -> tuple[date, list[tuple], list[dict]]:
    """1996〜2003年の9月末の Excel（区ごとのシート。町丁が3列ずつ横に並び、年齢の階級が縦に並ぶ）を
    (調査日, 世帯数・人口の行（区, 町丁, 値4つ）, 年齢別の行) にする。

    シートの縦に、同じ形の表（見出しの行から「世帯数」「人口総数」と21階級の行まで）が繰り返され、
    「（再掲）」の0〜14・15〜64・65歳以上の行は読まない。世帯数の男女の列は「-」。
    1999〜2001年の東区は、シートの終わりの数表（1999年は「大字弘」から、2000・2001年は「和白東３丁目」から）が、前の表と同じ町を
    もう一度載せている（和白東・大字上和白・高美台の6町と、1999年は大字弘）。終わりの表の値は3年とも同じで、1999・2000年の前の表の値は
    年ごとに動く（和白東３丁目の人口は 1998年990・1999年959・2000年955 に対し、終わりの表は976。2001年は前の表も976）ので、前の表の行を残し、
    同じ区で2度目に出た町の行は読まない。
    """
    as_of = date(year, 9, 30)
    towns = []
    ages = []
    seen = set()
    skipped = []
    wards = []
    for sheet_name, rows in sheets:
        ward = _clean(sheet_name)
        ward = ward if ward.endswith("区") else ward + "区"
        if ward not in WARD_CODES:
            raise ValueError(f"{year}: 区として読めないシート名です: {sheet_name!r}")
        wards.append(ward)
        serial = next((c for c in rows[0] if _is_number(c)), None)
        if serial is not None and _serial_date(serial) != as_of:
            raise ValueError(f"{year} {ward}: 日付の見出しが {_serial_date(serial)} です")
        starts = [i for i, row in enumerate(rows) if row and _clean(row[0]) == "年齢"]
        if not starts:
            raise ValueError(f"{year} {ward}: 年齢の表がありません")
        for start in starts:
            block = rows[start : start + 4 + len(AGE_GROUPS)]
            if len(block) < 4 + len(AGE_GROUPS):
                raise ValueError(f"{year} {ward}: 表が途中で終わっています（{start} 行目）")
            if _clean(block[2][0]) != "世帯数" or _clean(block[3][0]) != "人口総数":
                raise ValueError(f"{year} {ward}: 世帯数・人口総数の行がありません（{start} 行目）")
            labels = [_band_label(row[0]) for row in block[4:]]
            if labels != [g[0] for g in AGE_GROUPS]:
                raise ValueError(f"{year} {ward}: 年齢の階級が想定と違います: {labels}")
            for j in range(1, len(block[0]) - 2, 3):
                town = _clean(block[0][j])
                if not town:
                    continue
                if (ward, town) in seen:
                    # 前の表と同じ町を載せる、東区のシートの終わりの表の行。東区以外の重複は想定外なので止める
                    if ward != "東区":
                        raise ValueError(f"{year}: {ward}{town} が2か所にあります")
                    skipped.append(town)
                    continue
                seen.add((ward, town))
                household = block[2][j]
                total, male, female = block[3][j : j + 3]
                towns.append((ward, ROW_TOWN, town, [household, total, male, female]))
                ages.append(
                    _age_record(as_of, ward, town, TOTAL_LABEL, "", "", _number(total), _number(male), _number(female), url)
                )
                for (label, low, high), row in zip(AGE_GROUPS, block[4:]):
                    both, m, f = row[j : j + 3]
                    ages.append(
                        _age_record(
                            as_of, ward, town, label, str(low), "" if high is None else str(high),
                            _number(both), _number(m), _number(f), url,
                        )
                    )
    if wards != list(WARD_CODES):
        raise ValueError(f"{year}: 7区がそろいません: {wards}")
    if skipped:
        logger.info(f"  {year}: 東区の終わりの表の {len(skipped)} 行は前の表と同じ町なので読まない: {skipped}")
    return as_of, towns, ages


def _order(records: list[dict]) -> list[dict]:
    """日付の順に、その日付の中の行に 1 からの row_order を付ける。"""
    out = []
    counter: dict[str, int] = {}
    for record in sorted(records, key=lambda r: r["as_of_date"]):
        counter[record["as_of_date"]] = counter.get(record["as_of_date"], 0) + 1
        out.append(record | {"row_order": counter[record["as_of_date"]]})
    return out


def _order_ages(records: list[dict]) -> list[dict]:
    """年齢別の行の row_order は、その日付の町丁の順番（1 から）。1つの町丁の階級の行は同じ番号になる。"""
    out = []
    town_order: dict[tuple, int] = {}
    for record in sorted(records, key=lambda r: r["as_of_date"]):
        key = (record["as_of_date"], record["city_and_county"], record["street_address"])
        if key not in town_order:
            town_order[key] = 1 + sum(1 for k in town_order if k[0] == record["as_of_date"])
        out.append(record | {"row_order": town_order[key]})
    return out


def _fetch(path: Path, url: str, refresh: bool) -> str:
    if path.exists() and not refresh:
        return "cached"
    path.write_bytes(_get(url))
    return "downloaded"


def download_town_population(dest_dir: str) -> None:
    """福岡市オープンデータの Excel と CSV を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだファイルと取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).isoformat()
    entries = []

    # 男女別人口及び世帯数（月末、Excel）
    monthly_resources = sorted(
        ((_resource_year(r["name"]), r) for r in _resources(MONTHLY_PACKAGE)), key=lambda item: item[0]
    )
    monthly_years = [year for year, _ in monthly_resources]
    if not monthly_years or monthly_years != list(range(monthly_years[0], monthly_years[-1] + 1)):
        raise RuntimeError(f"男女別人口及び世帯数の年が連続していません: {monthly_years}")
    records: list[dict] = []
    monthly_dates: set[str] = set()
    for year, resource in monthly_resources:
        path = cache / f"monthly_{year}{Path(resource['url']).suffix}"
        status = _fetch(path, resource["url"], year > monthly_years[-1] - REFRESH_YEARS)
        by_date = _parse_monthly(path, year, resource["url"])
        count = 0
        for d, items in by_date.items():
            monthly_dates.add(d.isoformat())
            records.extend(items)
            count += len(items)
        entries.append(
            {
                "kind": "household",
                "year": str(year),
                "url": resource["url"],
                "fetched_at": fetched_at,
                "status": status,
                "row_count": count,
            }
        )
        logger.info(f"  monthly {year}: {len(by_date)} months, {count} rows ({status})")

    # 5歳階級別（9月末、CSV）。年齢別の表になり、Excel に無い時点は世帯数・人口の表にも足す
    age_resources = sorted(((_resource_year(r["name"]), r) for r in _resources(AGE_PACKAGE) if r["format"] == "CSV"),
                           key=lambda item: item[0])
    age_years = [year for year, _ in age_resources]
    if not age_years or age_years != list(range(age_years[0], age_years[-1] + 1)):
        raise RuntimeError(f"5歳階級別の年が連続していません: {age_years}")
    age_records: list[dict] = []
    extra_dates = []
    for year, resource in age_resources:
        path = cache / f"age_{year}.csv"
        status = _fetch(path, resource["url"], year > age_years[-1] - REFRESH_YEARS)
        as_of, towns, ages = _parse_csv(path, resource["url"])
        if as_of.year != year:
            raise ValueError(f"{resource['url']}: 調査年月日 {as_of} が {year} 年ではありません")
        age_records.extend(ages)
        if as_of.isoformat() not in monthly_dates:
            extra_dates.append(as_of.isoformat())
            records.extend(_record(as_of, w, k, t, v, resource["url"]) for w, k, t, v in towns)
        entries.append(
            {
                "kind": "age",
                "year": str(year),
                "url": resource["url"],
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(ages),
            }
        )
        logger.info(f"  age {year}: {len(towns)} towns, {len(ages)} rows ({status})")
    # 9月末の年齢別の Excel のうち、CSV より前の年（1996〜2003年）
    xls_resources = sorted(
        ((_resource_year(r["name"]), r) for r in _resources(AGE_XLS_PACKAGE) if r["format"] != "CSV"),
        key=lambda item: item[0],
    )
    xls_resources = [(year, r) for year, r in xls_resources if year < age_years[0]]
    xls_years = [year for year, _ in xls_resources]
    if not xls_years or xls_years != list(range(xls_years[0], age_years[0])):
        raise RuntimeError(f"年齢別の Excel の年が、CSV の前の年まで連続していません: {xls_years}")
    for year, resource in xls_resources:
        path = cache / f"age_{year}{Path(resource['url']).suffix}"
        status = _fetch(path, resource["url"], False)
        as_of, towns, ages = _parse_transposed(path, year, resource["url"])
        age_records.extend(ages)
        if as_of.isoformat() not in monthly_dates:
            extra_dates.append(as_of.isoformat())
            records.extend(_record(as_of, w, k, t, v, resource["url"]) for w, k, t, v in towns)
        entries.append(
            {
                "kind": "age_xls",
                "year": str(year),
                "url": resource["url"],
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(ages),
            }
        )
        logger.info(f"  age xls {year}: {len(towns)} towns, {len(ages)} rows ({status})")
    logger.info(f"  dates only in the age files: {extra_dates}")

    records = _order(records)
    age_records = _order_ages(age_records)
    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps({key: record[key] for key in _KEYS}, ensure_ascii=False) + "\n")
    with (dest / _AGE_OUTPUT_FILENAME).open("w", encoding="utf-8") as f:
        for record in age_records:
            f.write(json.dumps({key: record[key] for key in _AGE_KEYS}, ensure_ascii=False) + "\n")
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(
        f"  town_population: {len(records)} rows / {len({r['as_of_date'] for r in records})} dates, "
        f"town_population_by_age: {len(age_records)} rows / {len({r['as_of_date'] for r in age_records})} dates"
    )
