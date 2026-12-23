"""岐阜市統計書「町丁別世帯数及び人口」のダウンロード。

岐阜市統計書（各年版。公共データ利用規約（第1.0版）＝PDL1.0）の「2.人口」の Excel（xls）から、町丁別の世帯数と男女別人口
（住民基本台帳、各年 10 月 1 日現在）を取り込む。

- シート「７」: 町丁別の世帯数と人口。地区の合計の行の後に、その地区の町丁の行が並ぶ。全市の行は無い。
  平成 18〜21 年版は、1 ページに左右 2 段で並ぶ（左の段を読んでから右の段を読む）。
- シート「５」の「総数」の行の世帯数と、シート「３」の「総数」の行の人口・男・女を、全市の行にする。
- シート「５」の地区の行は、シート「７」の地区の合計の行の確認に使う。
- 記号は、「x」（記載をさし控える）を NULL、「－」（該当なし）を 0 にする。

版の一覧は統計書の一覧ページから作る。版ごとに「はじめに」のページの PDL1.0 の表示を確かめ、無ければ止まる。
取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点（_select_points）。型変換は dbt 側で行う。
"""

import http.client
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
INDEX_URL = "https://www.city.gifu.lg.jp/info/toukei/1008686/index.html"
# 「はじめに」のページに、この文があること（空白を除いて比べる）
LICENSE_SENTENCE = (
    "本書に掲載のコンテンツには特段の記載が無い限り、デジタル庁が定める"
    "「公共データ利用規約（第1.0版）」（PDL1.0）が適用されています。"
)

CITY_CODE = "21201"
CITY_NAME = "岐阜市"

REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

ROW_CITY = "市"
ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"

# 地区の名前（原典の並び順）。この順に現れる行を地区の合計の行とし、ほかの行を町丁の行とする
DISTRICTS = (
    "金華 京町 明徳 徹明 梅林 白山 華陽 本郷 木之本 本荘 日野 長良 長良西 長良東 島 早田 城西 三里 鷺山 加納 "
    "加納西 則武 常磐 長森南 長森北 長森西 長森東 木田 岩野田 岩野田北 黒野 方県 茜部 鶉 西郷 七郷 市橋 岩 鏡島 "
    "厚見 日置江 芥見 藍川 芥見東 芥見南 合渡 三輪南 三輪北 網代 柳津"
).split()

# 地区の合計の行が、「x」の町丁の分を含まない時点と地区
DISTRICT_EXCLUDES_SUPPRESSED = {date(year, 10, 1): "黒野" for year in range(2011, 2016)}

# 値の並びは (世帯数, 人口, 男, 女)
FIELDS = ("household_total", "population_total", "population_male", "population_female")

# ---- 原典の誤り（時点と対象を限る。原典が下の形でなくなったら止まる） ----

# 地区の合計の行の誤り: 町丁の行の和（世帯数・人口はシート「５」の値でもある）に置き換える
DISTRICT_ROW_CORRECTIONS = {
    (date(2006, 10, 1), "日置江"): {
        "wrong": ("1601", "2670", "1359", "1311"),
        "right": ("1601", "4668", "2349", "2319"),
    },
}
# 別の行の値が写っている行: 三輪北の地区の行と先頭の 15 町丁の値が、三輪南の「福富迎田」からの 16 行と同じ。
# 町丁の値は NULL にし、地区の行はシート「５」の世帯数と人口にする（男女は NULL）
COPIED_BLOCKS = {
    date(2008, 10, 1): {
        "district": "三輪北",
        "towns": 15,
        "source_district": "三輪南",
        "source_town": "福富迎田",
        "household_total": "971",
        "population_total": "2923",
    },
}
# 人口・男・女の列が 1 行下にずれている地区: 各行の値は、次の行にある。
# first_town は、先頭の町丁の行に書かれた値（地区の合計）
SHIFTED_DISTRICTS = {
    date(2015, 10, 1): {
        "district": "方県",
        "district_row": ("1002", "5408", "2558", "2850"),
        "first_town": ("2704", "1279", "1425"),
    },
}
# 名前が無く値だけがある行（ずれた列の末尾）
NAMELESS_ROWS = {date(2015, 10, 1): [("", "", "0", "0")]}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_ERA_START = {"令和": 2018, "平成": 1988}
_XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_next_request = 0.0


def _wait_turn() -> None:
    """リクエストを始める間隔を REQUEST_INTERVAL 秒以上空ける。"""
    global _next_request
    time.sleep(max(0.0, _next_request - time.monotonic()))
    _next_request = time.monotonic() + REQUEST_INTERVAL


def _get(url: str) -> bytes:
    """URL の中身。Content-Length より短ければ失敗にする。"""
    _wait_turn()
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
        body = resp.read()
        length = resp.headers.get("Content-Length")
    if length is not None and len(body) != int(length):
        raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
    return body


def _get_retrying(url: str) -> bytes:
    for attempt in range(RETRIES):
        try:
            return _get(url)
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _page(url: str) -> str:
    return _get_retrying(url).decode("utf-8")


# ---- ページの読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _links(base: str, html: str) -> list[tuple[str, str]]:
    return [
        (urljoin(base, href), _compact(unescape(re.sub(r"<[^>]+>", "", text))))
        for href, text in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
    ]


def _one(links: list[tuple[str, str]], match, where: str) -> str:
    urls = list(dict.fromkeys(url for url, text in links if match(url, text)))
    if len(urls) != 1:
        raise ValueError(f"{where}: リンクが 1 つに決まりません: {urls}")
    return urls[0]


def editions(html: str) -> dict[date, str]:
    """統計書の一覧ページから、表の時点（版の年の 10 月 1 日）ごとの版のページ。"""
    result: dict[date, str] = {}
    for url, text in _links(INDEX_URL, html):
        match = re.fullmatch(r"(令和|平成)(元|\d+)年版岐阜市統計書", text)
        if not match:
            continue
        year = _ERA_START[match[1]] + (1 if match[2] == "元" else int(match[2]))
        as_of = date(year, 10, 1)
        if result.setdefault(as_of, url) != url:
            raise ValueError(f"{text}: 版のページが 2 つあります")
    return result


def check_license(html: str, url: str) -> None:
    text = _compact(unescape(re.sub(r"<[^>]+>", "", html)))
    if _compact(LICENSE_SENTENCE) not in text:
        raise ValueError(f"{url}: PDL1.0 の表示がありません")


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


def _edition_file(edition_url: str) -> tuple[str, str]:
    """版のページから、ライセンスの表示を確かめて、「2.人口」のページと xls の URL を返す。"""
    links = _links(edition_url, _page(edition_url))
    foreword = _one(links, lambda _, text: "はじめに" in text, edition_url)
    check_license(_page(foreword), foreword)
    page = _one(links, lambda _, text: text.startswith("2.人口"), edition_url)
    url = _one(_links(page, _page(page)), lambda url, _: url.endswith(".xls"), page)
    return page, url


# ---- シートの読み取り ----


def _value(cell, where: str) -> str:
    """数値のセル。整数の文字列、「x」、空欄は空文字。「－」は 0。"""
    if isinstance(cell, float) and cell == int(cell):
        return str(int(cell))
    text = _compact(cell)
    if text == "":
        return ""
    if text == "-":
        return "0"
    if text in ("x", "X"):
        return "x"
    if re.fullmatch(r"\d+(\.0+)?", text):
        return str(int(float(text)))
    raise ValueError(f"{where}: 数値として読めないセルです: {cell!r}")


def _name(cell, where: str) -> str:
    name = _compact(cell)
    if any(unicodedata.category(c) in ("Cc", "Co", "Cn") or c == "\ufffd" for c in name):
        raise ValueError(f"{where}: 名前に読めない文字があります: {cell!r}")
    return name


def _check_title(rows: list[list], title: str, as_of: date, where: str) -> None:
    head = [_compact(c) for row in rows[:5] for c in row if _compact(c)]
    if not "".join(head).startswith(title):
        raise ValueError(f"{where}: 題名が「{title}」ではありません: {head[:3]}")
    labels = [m for c in head for m in re.findall(r"(令和|平成)(元|\d+)年(\d+)月(\d+)日現在", c)]
    dates = {date(_ERA_START[e] + (1 if y == "元" else int(y)), int(m), int(d)) for e, y, m, d in labels}
    if dates != {as_of}:
        raise ValueError(f"{where}: シートの日付が {as_of} ではありません: {sorted(dates)}")


def town_rows(rows: list[list], as_of: date, where: str) -> list[tuple[str, tuple]]:
    """シート「７」の (名前, (世帯数, 人口, 男, 女)) を原典の順に返す。名前の無い行も値があれば返す。「x」は空文字。"""
    _check_title(rows, "7.町丁別世帯数及び人口", as_of, where)
    width = max(len(row) for row in rows)
    pages: list[list[list]] = [[]]
    for row in rows:
        row = list(row) + [""] * (width - len(row))
        if _compact(row[0]).startswith("7.町丁別"):
            pages.append([])
        else:
            pages[-1].append(row)
    # 右の段がある版は、6 列目に「町名」の見出しがある
    blocks = [0, 5] if any(len(row) > 5 and _compact(row[5]) == "町名" for page in pages for row in page) else [0]
    result = []
    for page in pages:
        for row in page:
            if any(_compact(c) for c in row[blocks[-1] + 5 :]):
                raise ValueError(f"{where}: 表の外に値があります: {row}")
        for start in blocks:
            for row in page:
                cells = (list(row[start : start + 5]) + [""] * 5)[:5]
                compact = [_compact(c) for c in cells]
                name, rest = compact[0], compact[1:]
                if name == "町名" or not any(compact):
                    continue
                # 見出しの 2 行目と、日付の行
                if not name and (
                    rest == ["", "総数", "男", "女"] or all(re.fullmatch(r"(\(.+現在\))?", c) for c in rest)
                ):
                    continue
                spot = f"{where} {name or '名前の無い行'}"
                values = tuple(_value(c, spot) for c in cells[1:])
                if "x" in values and set(values) != {"x"}:
                    raise ValueError(f"{spot}: 一部の値だけが「x」です: {values}")
                result.append((_name(cells[0], spot), tuple("" if v == "x" else v for v in values)))
    return result


def _total_row(rows: list[list]) -> dict[str, list]:
    """名前ごとの、名前より右の空でないセル（先に現れた行）。"""
    result: dict[str, list] = {}
    for row in rows:
        cells = [c for c in row if _compact(c)]
        if len(cells) > 1:
            result.setdefault(_compact(cells[0]), cells[1:])
    return result


def city_values(rows3: list[list], rows5: list[list], as_of: date, where: str) -> tuple:
    """全市の (世帯数, 人口, 男, 女)。世帯数はシート「５」、人口・男・女はシート「３」の「総数」の行。"""
    _check_title(rows3, "3.年齢", as_of, f"{where} シート3")
    _check_title(rows5, "5.人口統計", as_of, f"{where} シート5")
    total3 = next((row[1:4] for row in rows3 if _compact(row[0]) == "総数"), None)
    total5 = _total_row(rows5).get("総数")
    if total3 is None or total5 is None:
        raise ValueError(f"{where}: 「総数」の行がありません")
    population, male, female = (_value(c, where) for c in total3)
    household = _value(total5[0], where)
    if _value(total5[1], where) != population or int(male) + int(female) != int(population):
        raise ValueError(f"{where}: シート「３」と「５」の総人口が合いません")
    return (household, population, male, female)


def district_totals(rows5: list[list], where: str) -> dict[str, tuple[str, str]]:
    """シート「５」の地区ごとの (世帯数, 総人口)。"""
    table = _total_row(rows5)
    missing = [d for d in DISTRICTS if d not in table]
    if missing:
        raise ValueError(f"{where}: シート「５」に地区の行がありません: {missing}")
    return {d: (_value(table[d][0], where), _value(table[d][1], where)) for d in DISTRICTS}


# ---- 地区と町丁への組み立て ----


def group_districts(rows: list[tuple[str, tuple]], as_of: date, where: str) -> dict[str, dict]:
    """地区の合計の行と、その下の町丁の行にまとめる。"""
    groups: dict[str, dict] = {}
    nameless = []
    current = None
    for name, values in rows:
        if current is None and name != DISTRICTS[0]:
            raise ValueError(f"{where}: 最初の地区の前に行があります: {name}")
        if not name:
            nameless.append(values)
            groups[current]["after"].append(values)
        elif len(groups) < len(DISTRICTS) and name == DISTRICTS[len(groups)]:
            current = name
            groups[name] = {"values": values, "towns": [], "after": []}
        else:
            groups[current]["towns"].append([name, values])
    if list(groups) != DISTRICTS:
        raise ValueError(f"{where}: 地区の行が足りません: {DISTRICTS[len(groups):][:3]} 以降")
    if nameless != NAMELESS_ROWS.get(as_of, []):
        raise ValueError(f"{where}: 名前の無い行が想定と違います（NAMELESS_ROWS）: {nameless}")
    return groups


def _sum(towns: list) -> list[int]:
    return [sum(int(values[i]) for _, values in towns if values[i]) for i in range(4)]


def correct(groups: dict[str, dict], as_of: date, where: str) -> None:
    """原典の誤りを直す。対象が想定の形でなければ止まる。"""
    for (when, district), fix in DISTRICT_ROW_CORRECTIONS.items():
        if when != as_of:
            continue
        group = groups[district]
        if group["values"] != fix["wrong"]:
            raise ValueError(f"{where} {district}: DISTRICT_ROW_CORRECTIONS の対象が原典にありません: {group['values']}")
        if tuple(str(n) for n in _sum(group["towns"])) != fix["right"]:
            raise ValueError(f"{where} {district}: DISTRICT_ROW_CORRECTIONS の値が町丁の和と違います")
        group["values"] = fix["right"]

    if fix := COPIED_BLOCKS.get(as_of):
        group = groups[fix["district"]]
        source = groups[fix["source_district"]]["towns"]
        names = [name for name, _ in source]
        start = names.index(fix["source_town"]) if fix["source_town"] in names else len(names)
        copied = [values for _, values in source[start : start + fix["towns"] + 1]]
        target = [group["values"]] + [values for _, values in group["towns"][: fix["towns"]]]
        if len(copied) != fix["towns"] + 1 or copied != target:
            raise ValueError(f"{where} {fix['district']}: COPIED_BLOCKS の対象が原典にありません")
        for town in group["towns"][: fix["towns"]]:
            town[1] = ("", "", "", "")
        group["values"] = (fix["household_total"], fix["population_total"], "", "")

    if fix := SHIFTED_DISTRICTS.get(as_of):
        group = groups[fix["district"]]
        towns = group["towns"]
        if group["values"] != fix["district_row"] or towns[0][1][1:] != fix["first_town"] or len(group["after"]) != 1:
            raise ValueError(f"{where} {fix['district']}: SHIFTED_DISTRICTS の対象が原典にありません")
        following = [values[1:] for _, values in towns[1:]] + [group["after"][0][1:]]
        group["values"] = (group["values"][0], *towns[0][1][1:])
        for town, shifted in zip(towns, following, strict=True):
            town[1] = (town[1][0], *shifted)


def _below(total: int, parent: int, i: int) -> bool:
    """欠けた行がある和の検査。世帯数と人口は親より小さい。男と女は、欠けた行が 0 人のことがあるので親以下。"""
    return total < parent if i < 2 else total <= parent


def check_sums(groups: dict[str, dict], city: tuple, sheet5: dict, as_of: date, where: str) -> None:
    """町丁の和が地区の行と、地区の行がシート「５」と、地区の和が全市の行と合うこと。

    世帯数が空の町丁（「x」と、値を NULL にした行）がある地区は、世帯数と人口の町丁の和が地区の行より小さく、男と女は地区の行以下。
    ただし DISTRICT_EXCLUDES_SUPPRESSED の地区の行は「x」の分を含まず、町丁の和と同じで、シート「５」より小さい。
    """
    excluding = DISTRICT_EXCLUDES_SUPPRESSED.get(as_of)
    for district, group in groups.items():
        values, towns = group["values"], group["towns"]
        hidden = any(not town_values[0] for _, town_values in towns)
        for i, total in enumerate(_sum(towns)):
            if not values[i]:
                continue
            ok = _below(total, int(values[i]), i) if hidden and district != excluding else total == int(values[i])
            if not ok:
                raise ValueError(f"{where} {district}: {FIELDS[i]} が町丁の和と合いません: {values[i]} / {total}")
        for i, expected in enumerate(sheet5[district]):
            ok = int(values[i]) < int(expected) if district == excluding else values[i] == expected
            if not ok:
                raise ValueError(f"{where} {district}: {FIELDS[i]} がシート「５」と合いません: {values[i]} / {expected}")
    for i in range(4):
        total = sum(int(g["values"][i]) for g in groups.values() if g["values"][i])
        partial = any(not g["values"][i] for g in groups.values()) or excluding is not None
        ok = _below(total, int(city[i]), i) if partial else total == int(city[i])
        if not ok:
            raise ValueError(f"{where}: {FIELDS[i]} の地区の和が全市と合いません: {city[i]} / {total}")


def parse_workbook(sheets: dict[str, list[list]], as_of: date, url: str) -> list[dict]:
    """シート番号ごとの行から、全市・地区・町丁の行を作る。"""
    where = as_of.isoformat()
    groups = group_districts(town_rows(sheets["7"], as_of, where), as_of, where)
    correct(groups, as_of, where)
    city = city_values(sheets["3"], sheets["5"], as_of, where)
    check_sums(groups, city, district_totals(sheets["5"], where), as_of, where)

    entries = [(ROW_CITY, "", city)]
    for district, group in groups.items():
        entries.append((ROW_DISTRICT, district, group["values"]))
        entries.extend((ROW_TOWN, name, values) for name, values in group["towns"])
    return [
        {
            "year": str(as_of.year),
            "as_of_date": where,
            "row_order": order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": row_type,
            "street_address": name,
            **dict(zip(FIELDS, values, strict=True)),
            "source_url": url,
        }
        for order, (row_type, name, values) in enumerate(entries, 1)
    ]


def read_sheets(data: bytes) -> dict[str, list[list]]:
    """シート名が 3・5・7 のシートの行。"""
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    by_name = {_compact(name): name for name in book.sheet_names()}
    result = {}
    for number in ("3", "5", "7"):
        sheet = book.sheet_by_name(by_name[number])
        result[number] = [sheet.row_values(i) for i in range(sheet.nrows)]
    return result


# ---- 出力 ----


def _cache_path(cache: Path, url: str) -> Path:
    return cache / re.sub(r"[^0-9A-Za-z._-]", "_", "_".join(url.split("/")[-4:]))


def _fetch_file(url: str, path: Path, refresh: bool) -> str:
    """xls を取得してキャッシュに置く。"""
    if path.exists() and not refresh:
        return "cached"
    data = _get_retrying(url)
    if not data.startswith(_XLS_MAGIC):
        raise OSError(f"{url}: xls ではありません")
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_bytes(data)
    temporary.replace(path)
    return "downloaded"


def _write(f, rows: list[dict]) -> None:
    for row in rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    found = editions(_page(INDEX_URL))
    if not found:
        raise RuntimeError(f"統計書の版が見つかりません: {INDEX_URL}")
    selected = _select_points(found)
    logger.info(f"  points: {len(selected)} ({selected[0]} - {selected[-1]})")

    fetched_at = datetime.now(UTC).isoformat()
    refresh_from_year = selected[-1].year - REFRESH_YEARS + 1
    entries = []
    row_count = 0
    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as out:
        for as_of in selected:
            page, url = _edition_file(found[as_of])
            path = _cache_path(cache, url)
            status = _fetch_file(url, path, as_of.year >= refresh_from_year)
            rows = parse_workbook(read_sheets(path.read_bytes()), as_of, url)
            _write(out, rows)
            row_count += len(rows)
            entries.append(
                {
                    "kind": "population",
                    "as_of_date": as_of.isoformat(),
                    "page": page,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": status,
                    "row_count": len(rows),
                }
            )
            logger.info(f"  {as_of}: {len(rows)} rows")
    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as out:
        _write(out, entries)
    logger.info(f"  town_population: {row_count} rows / {len(selected)} points")
