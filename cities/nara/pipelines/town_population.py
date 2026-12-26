"""奈良市統計書「統計なら」の町別の世帯数と人口のダウンロード。

各年版の「人口」のページにある「町別世帯数、人口」の Excel（クリエイティブ・コモンズ表示 2.1 日本ライセンス）を取り込む。
表は各年 4 月 1 日現在の住民基本台帳人口で、1 枚のシートに「町名・世帯数・総数・男・女」の段が横に並び、
ページごとに見出しの行が繰り返される。地区の合計の行の後に、その地区の町の行が続く。
見出しの行から次の見出しの行までを 1 ページとし、ページの中は左の段から順に読む。型変換は dbt 側で行う。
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
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.nara.lg.jp"
# 統計書「統計なら」の各年版の一覧
INDEX_PAGE = SITE + "/soshiki/7/9175.html"
# 各年版の人口のページに、この文とライセンスへのリンクがあること
LICENSE_SENTENCE = "このページに掲載されているデータは、クリエイティブ・コモンズ表示2.1日本ライセンス"
LICENSE_URL = "https://creativecommons.org/licenses/by/2.1/jp/"

CITY_CODE = "29201"
CITY_NAME = "奈良市"

FIRST_YEAR = 2016
REQUEST_INTERVAL = 1.0
RETRIES = 5
REFRESH_EDITIONS = 2

ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"

# Excel の町名で外字（私用領域の文字）になっている漢字。表に無い外字があるときは止まる
GAIJI = str.maketrans(
    {
        "\ue07e": "塚",
        "\ue27d": "祁",
        "\ue43a": "餅",
        "\ue478": "樋",
        "\ue60b": "樽",
        "\uef16": "家",
        "\uef20": "久",
        "\uef2e": "公",
        "\uef3d": "松",
        "\uef45": "船",
        "\uef54": "辻",
    }
)

_ERA_START = {"令和": 2018, "平成": 1988}
_DATE_SENTENCE = re.compile(r"住民基本台帳による(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日現在の人口")
# ページの下の余白にあるページ番号（「14.人口」「人口15.」）
_PAGE_FOOTER = re.compile(r"\d+\.人口|人口\d+\.")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    """URL の中身。リクエストの間隔を空け、失敗したら取り直す。403 は取り直さない。"""
    for attempt in range(RETRIES):
        time.sleep(REQUEST_INTERVAL)
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except OSError as error:
            if getattr(error, "code", None) == 403 or attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


# ---- ページ ----


def _compact(value: str) -> str:
    """全角を半角にそろえ（NFKC）、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _text(html: str) -> str:
    return _compact(unescape(re.sub(r"<[^>]+>", "", html)))


def _anchors(html: str, base: str) -> list[tuple[str, str]]:
    """（絶対 URL, リンクの文字）。"""
    return [
        (urljoin(base, unescape(href)), _text(label))
        for href, label in re.findall(r'<a\b[^>]*?href="([^"]*)"[^>]*>(.*?)</a>', html, re.S)
    ]


def _one_link(html: str, base: str, pattern: str) -> str:
    found = {url for url, label in _anchors(html, base) if re.search(pattern, label)}
    if len(found) != 1:
        raise RuntimeError(f"{base}: 「{pattern}」のリンクが 1 つではありません: {sorted(found)}")
    return found.pop()


def editions(html: str) -> dict[int, str]:
    """一覧のページにある FIRST_YEAR 年版以降の 年（西暦） -> 年版のページの URL。"""
    found: dict[int, str] = {}
    for url, label in _anchors(html, INDEX_PAGE):
        match = re.match(r"奈良市統計書「統計なら」(令和|平成)(元|\d+)年版", label)
        if not match:
            continue
        year = _ERA_START[match[1]] + (1 if match[2] == "元" else int(match[2]))
        if year < FIRST_YEAR:
            continue
        if found.setdefault(year, url) != url:
            raise RuntimeError(f"{INDEX_PAGE}: {year} 年版のページが 2 つあります: {found[year]} {url}")
    if not found or sorted(found) != list(range(FIRST_YEAR, max(found) + 1)):
        raise RuntimeError(f"{INDEX_PAGE}: {FIRST_YEAR} 年版からの並びが欠けています: {sorted(found)}")
    return found


def population_page(html: str, edition: str, latest: bool) -> str | None:
    """年版のページにある人口のページの URL。

    最新の年版にまだ人口のページが無いときは None。それより前の年版に無いとき、2 つ以上あるときは止まる。"""
    pattern = r"-0?2\.人口$"
    if latest and not any(re.search(pattern, label) for _, label in _anchors(html, edition)):
        return None
    return _one_link(html, edition, pattern)


def table_url(html: str, page: str) -> str:
    """人口のページがライセンスの表示を載せていることを確かめ、町別の表の URL を返す。"""
    if LICENSE_SENTENCE not in _text(html) or LICENSE_URL not in {url for url, _ in _anchors(html, page)}:
        raise RuntimeError(f"{page}: CC BY 2.1 JP の表示がありません")
    url = _one_link(html, page, r"町別世帯数、人口")
    if not re.search(r"\.xlsx?$", url):
        raise RuntimeError(f"{page}: 町別の表が Excel ではありません: {url}")
    return url


# ---- Excel ----


def read_sheets(data: bytes) -> list[list[list]]:
    """すべてのシートの行。空のセルは None。.xls と .xlsx の両方を読む。"""
    import io

    if data.startswith(b"PK"):
        import openpyxl

        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        grids = [[list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets]
    else:
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        grids = [[sheet.row_values(i) for i in range(sheet.nrows)] for sheet in book.sheets()]
    return [[[None if cell == "" else cell for cell in row] for row in grid] for grid in grids]


def _blocks(row: list) -> list[tuple[int, int]]:
    """見出しの行の段。（町名の列, 世帯数の列）。見出しの行でなければ空。"""
    labels = {i: _compact(str(v)) for i, v in enumerate(row) if v is not None}
    starts = [i for i, v in labels.items() if v == "町名"]
    households = [i for i, v in labels.items() if v == "世帯数"]
    if not starts:
        return []
    if len(starts) != len(households) or any(s >= h for s, h in zip(starts, households)):
        raise ValueError(f"見出しの段が読めません: {labels}")
    return list(zip(starts, households))


def _name(cells: list) -> str:
    """段の町名の列の文字。数値だけのセル（余白のページ番号）は含めない。"""
    text = _compact("".join(v for v in cells if isinstance(v, str)).translate(GAIJI))
    if any(unicodedata.category(c) in ("Co", "Cn", "Cc", "Cf") or c == "\ufffd" for c in text):
        raise ValueError(f"町の名前に読めない文字があります: {text!r}")
    return "" if _PAGE_FOOTER.fullmatch(text) else text


def _values(cells: list, where: str) -> list[int] | None:
    """世帯数・総数・男・女。4 つとも空なら None。「－」は 0。"""
    cells = [None if isinstance(v, str) and (not v.strip() or _PAGE_FOOTER.fullmatch(_compact(v))) else v for v in cells]
    if all(v is None for v in cells):
        return None
    if [_compact(v) for v in cells if isinstance(v, str)] == ["総数", "男", "女"]:
        return None
    values = []
    for v in cells:
        if isinstance(v, str) and v.strip() in ("-", "－"):
            values.append(0)
        elif isinstance(v, (int, float)) and v == int(v) and v >= 0:
            values.append(int(v))
        else:
            raise ValueError(f"{where}: 数値として読めません: {cells}")
    return values


def _is_note(row: list) -> bool:
    """ページの前書き・見出し（「(つづき)」を含む）・出典の行。"""
    text = _compact("".join(v for v in row if isinstance(v, str)))
    return "現在の人口を掲げた" in text or "町別世帯数、人口" in text or text == "資料:市民課"


def table_rows(sheets: list[list[list]], where: str) -> list[tuple[str, list[int]]]:
    """表の（町名か地区名, [世帯数, 総数, 男, 女]）を、ページごとに左の段から順に返す。"""
    rows = []
    for grid in sheets:
        pages: list[tuple[list[tuple[int, int]], list[list]]] = []
        for row in grid:
            blocks = _blocks(row)
            if blocks:
                pages.append((blocks, []))
            elif pages and not _is_note(row):
                pages[-1][1].append(row)
        for blocks, body in pages:
            for start, household in blocks:
                for row in body:
                    row = row + [None] * (household + 4 - len(row))
                    name = _name(row[start:household])
                    values = _values(row[household : household + 4], f"{where} {name}")
                    if bool(name) != (values is not None):
                        raise ValueError(f"{where}: 町名と数値の片方だけがある行があります: {name!r} {values}")
                    if name:
                        rows.append((name, values))
    if not rows:
        raise ValueError(f"{where}: 表の行がありません")
    return rows


def sheet_date(sheets: list[list[list]], where: str) -> date:
    """表の前書きにある「住民基本台帳による…現在の人口」の日付。1 つであること。"""
    found = set()
    for grid in sheets:
        for row in grid:
            match = _DATE_SENTENCE.search(_compact("".join(v for v in row if isinstance(v, str))))
            if match:
                year = _ERA_START[match[1]] + (1 if match[2] == "元" else int(match[2]))
                found.add(date(year, int(match[3]), int(match[4])))
    if len(found) != 1:
        raise ValueError(f"{where}: 現在日が 1 つに定まりません: {sorted(found)}")
    return found.pop()


def fix_totals(district: list[int], members: list[tuple[str, list[int]]], where: str) -> list[tuple[str, list[int]]]:
    """町の総数だけが誤っている行を直す。

    男 + 女が総数と違う町が地区の中で 1 つだけで、原典の町の総数の和が地区の行の総数と合わず、
    その町の総数を男 + 女にすると合うときに限る。それ以外の男女の不一致は止まる。"""
    wrong = [name for name, v in members if v[2] + v[3] != v[1]]
    if district[2] + district[3] != district[1]:
        raise ValueError(f"{where}: 地区の行の男 + 女が総数と違います: {district}")
    if not wrong:
        return members
    fixed = [(name, [v[0], v[2] + v[3], v[2], v[3]]) for name, v in members]
    if len(wrong) != 1 or sum(v[1] for _, v in members) == district[1] or sum(v[1] for _, v in fixed) != district[1]:
        raise ValueError(f"{where}: 男 + 女が総数と違う町があります: {wrong}")
    logger.warning(f"  {where}: 総数を男 + 女に直します: {wrong}")
    return fixed


def parse_population(year: int, url: str, sheets: list[list[list]]) -> list[dict]:
    """1 つの年版の行。地区の行の後にその地区の町の行が続き、町の和が地区の行と一致すること。"""
    where = f"{url} {year}年版"
    as_of = sheet_date(sheets, where)
    if as_of != date(year, 4, 1):
        raise ValueError(f"{where}: 現在日 {as_of} が年版の 4 月 1 日ではありません")
    groups: list[tuple[str, list[int], list[tuple[str, list[int]]]]] = []
    for name, values in table_rows(sheets, where):
        if name.endswith("地区"):
            groups.append((name, values, []))
        elif groups:
            groups[-1][2].append((name, values))
        else:
            raise ValueError(f"{where} {name}: 地区の行の前に町の行があります")
    # 同じ名前の町が別の地区にあることはある（南新町）。同じ地区の中では 1 行
    keys = [name for name, *_ in groups] + [f"{district} {name}" for district, _, members in groups for name, _ in members]
    duplicated = sorted({k for k in keys if keys.count(k) > 1})
    if duplicated:
        raise ValueError(f"{where}: 同じ名前が 2 行あります: {duplicated}")
    records = []
    for district, values, members in groups:
        members = fix_totals(values, members, f"{where} {district}")
        sums = [sum(column) for column in zip(*(v for _, v in members))]
        if sums != values:
            raise ValueError(f"{where} {district}: 町の和 {sums} が地区の行 {values} と違います")
        for row_type, name, row in [(ROW_DISTRICT, district, values)] + [(ROW_TOWN, n, v) for n, v in members]:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": CITY_CODE,
                    "city_and_county": CITY_NAME,
                    "row_type": row_type,
                    "street_address": name,
                    "household_total": str(row[0]),
                    "population_total": str(row[1]),
                    "population_male": str(row[2]),
                    "population_female": str(row[3]),
                    "source_url": url,
                }
            )
    return records


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各年版の表を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と URL は source.ndjson に記録する。

    新しい REFRESH_EDITIONS 年版の表は毎回取得し直す。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    pages = editions(_get(INDEX_PAGE).decode("utf-8"))
    entries, records = [], []
    for year, edition in sorted(pages.items()):
        page = population_page(_get(edition).decode("utf-8"), edition, year == max(pages))
        if page is None:
            logger.warning(f"  {edition}: {year} 年版の人口のページがまだ無いので飛ばします")
            continue
        url = table_url(_get(page).decode("utf-8"), page)
        path = cache / url.rsplit("/", 1)[-1]
        if path.exists() and year <= max(pages) - REFRESH_EDITIONS:
            status = "cached"
        else:
            body = _get(url)
            if body.lstrip().startswith(b"<"):
                raise OSError(f"{url}: Excel ではなく HTML が返りました")
            temporary = path.with_suffix(".part")
            temporary.write_bytes(body)
            temporary.replace(path)
            status = "downloaded"
        rows = parse_population(year, url, read_sheets(path.read_bytes()))
        records += rows
        entries.append(
            {
                "kind": "population",
                "as_of_date": rows[0]["as_of_date"],
                "page": page,
                "url": url,
                "fetched_at": datetime.now(UTC).isoformat(),
                "status": status,
                "row_count": len(rows),
            }
        )
        logger.info(f"  {year}: {len(rows)} rows")
    _write(dest / _OUTPUT_FILENAME, records)
    _write(dest / _SOURCE_FILENAME, entries)
