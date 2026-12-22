"""さいたま市「町名別人口表（時系列結果）」「町丁字別年齢別人口」のダウンロード。

埼玉県オープンデータポータルサイトのさいたま市のデータセットから、住民基本台帳による町丁別の人口を取り込む。
取り込むのは、リソースのページに公共データ利用規約（第1.0版）の表示があるものだけで、表示が無ければ止める。

- 「町名別人口表（時系列結果）」: 平成24年8月1日から最新までの各月1日現在の、区・町名ごとの人口・男・女・世帯数を1つの CSV にまとめたもの。
- 「町丁字別年齢別人口・世帯数」: 各年1月1日現在の、区・町（丁）字ごとの各歳（0〜99歳、100歳以上、不詳）の総数・男・女の CSV。
  年ごとに別のデータセットで、ポータルに載っている年だけを取り込む。

取り込む時点は、世帯数・人口が各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と最新の時点だけ（_select_points）。
CI はキャッシュが無く毎回全時点を取り直すので、各年1時点に絞っている。年齢別は載っている年の1月1日の時点をすべて取り込む。
型変換は dbt 側で行う。

データソース: 埼玉県オープンデータポータルサイト（さいたま市）
https://opendata.pref.saitama.lg.jp/datasets?organization_id=25
"""

import csv
import io
import json
import logging
import re
import time
import unicodedata
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

PORTAL = "https://opendata.pref.saitama.lg.jp"
# さいたま市（組織 25）のデータセットの一覧。ページ番号を付けてたどる
LIST_URL = f"{PORTAL}/datasets?organization_id=25"

SERIES_TITLE = "町名別人口表（時系列結果）"
AGE_TITLE = "町丁字別年齢別人口"
AGE_RESOURCE = "町丁字別・年齢別人口"

# 取り込むのは商用利用と再配布が許諾された公共データ利用規約（第1.0版）のリソースだけ。リソースのページにこの表示が無ければ止める
LICENSE_LABEL = "PDL1.0"

# 一覧のページ数の上限（無限に続くのを避ける）
MAX_LIST_PAGES = 20

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.5

# 区名 -> 全国地方公共団体コード（上5桁）。2005年4月の岩槻市編入より前の9区や、2003年4月の区制施行より前の時点は取り込まない
# （時系列は平成24年8月1日から）。区は名前で決める
WARD_CODES = {
    "西区": "11101",
    "北区": "11102",
    "大宮区": "11103",
    "見沼区": "11104",
    "中央区": "11105",
    "桜区": "11106",
    "浦和区": "11107",
    "南区": "11108",
    "緑区": "11109",
    "岩槻区": "11110",
}

ROW_TOWN = "町丁"

# 年齢の行: 0〜99歳、100歳以上、年齢不詳。1つの町丁に1行ずつそろう
AGE_UNKNOWN = "年齢不詳"
AGE_GROUPS = [f"{age}歳" for age in range(100)] + ["100歳以上", AGE_UNKNOWN]

_ERA_START = {"令和": 2018, "平成": 1988}

_SERIES_HEADER = ["区名", "町名", "時点", "人口総数", "男", "女", "世帯数"]
_AGE_HEADER = ["年", "区名", "町（丁）字名", "年齢", "総数", "男", "女"]

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300) as resp:
        return resp.read()


def _text(url: str) -> str:
    return _get(url).decode("utf-8")


# ---- ポータルのページをたどってファイルの URL を集める ----


def _plain(html: str) -> list[str]:
    """ページの文字を行にして返す（タグ・スクリプト・スタイルを除く）。"""
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.DOTALL)
    lines = unescape(re.sub(r"<[^>]+>", "\n", body)).split("\n")
    return [line.strip() for line in lines if line.strip()]


def _datasets(html: str) -> list[tuple[str, str]]:
    """一覧のページの (データセットのページの URL, タイトル) を返す。"""
    found = []
    for href, label in re.findall(
        r'<a [^>]*href="([^"]*/datasets/\d+)"[^>]*>(.*?)</a>', html, re.DOTALL
    ):
        lines = _plain(label)
        if lines:
            found.append((urljoin(PORTAL, unescape(href)), lines[0]))
    return found


def list_datasets() -> list[tuple[str, str]]:
    """さいたま市のデータセットの (URL, タイトル) を、一覧のすべてのページから集める。"""
    found: list[tuple[str, str]] = []
    for page in range(1, MAX_LIST_PAGES + 1):
        datasets = _datasets(_text(f"{LIST_URL}&page={page}"))
        new = [item for item in datasets if item not in found]
        if not new:
            break
        found.extend(new)
    return found


def _dataset_resources(html: str) -> list[tuple[str, str]]:
    """データセットのページの (リソースのページの URL, リソース名) を返す。"""
    found = []
    for href, label in re.findall(
        r'<a [^>]*href="([^"]*/resources/\d+)"[^>]*class="is-resource"[^>]*>(.*?)</a>',
        html,
        re.DOTALL,
    ):
        names = re.findall(r"<dt>(.*?)</dt>", label, re.DOTALL)
        if names:
            found.append((urljoin(PORTAL, unescape(href)), _plain(names[0])[0]))
    return found


def _field(lines: list[str], label: str) -> str | None:
    """リソースのページで、見出し（label）の次の行の値。"""
    if label in lines:
        index = lines.index(label) + 1
        if index < len(lines):
            return lines[index]
    return None


def _resource_download(resource_url: str, html: str) -> str:
    """リソースのページから、公共データ利用規約（第1.0版）の表示を確かめて、ダウンロードの URL を返す。"""
    license_label = _field(_plain(html), "ライセンス")
    if license_label is None or not license_label.startswith(LICENSE_LABEL):
        raise RuntimeError(
            f"{resource_url}: 公共データ利用規約（第1.0版）の表示がありません: {license_label!r}"
        )
    number = re.search(r"/resources/(\d+)", resource_url).group(1)
    return f"{PORTAL}/resource_download/{number}"


def _as_of_year(description: str) -> int:
    """データセットの説明「令和8年1月1日時点」から年（西暦）を返す。"""
    found = re.search(r"(令和|平成)(元|\d+)年1月1日時点", description)
    if found is None:
        raise RuntimeError(
            f"データセットの説明に「○年1月1日時点」がありません: {description!r}"
        )
    era, number = found.groups()
    return _ERA_START[era] + (1 if number == "元" else int(number))


def series_source() -> tuple[str, str]:
    """時系列の CSV の (リソースのページの URL, ダウンロードの URL)。"""
    matches = [url for url, title in list_datasets() if SERIES_TITLE in title]
    if len(matches) != 1:
        raise RuntimeError(
            f"「{SERIES_TITLE}」のデータセットが {len(matches)} 件あります"
        )
    resources = _dataset_resources(_text(matches[0]))
    if len(resources) != 1:
        raise RuntimeError(f"{matches[0]}: リソースが {len(resources)} 件あります")
    page = resources[0][0]
    return page, _resource_download(page, _text(page))


def age_sources() -> dict[int, tuple[str, str]]:
    """年齢別の CSV の 年（西暦） -> (リソースのページの URL, ダウンロードの URL)。"""
    sources: dict[int, tuple[str, str]] = {}
    for url, title in list_datasets():
        if AGE_TITLE not in title:
            continue
        html = _text(url)
        lines = _plain(html)
        year = _as_of_year(" ".join(lines))
        matches = [
            page
            for page, name in _dataset_resources(html)
            if name.endswith(AGE_RESOURCE)
        ]
        if len(matches) != 1:
            raise RuntimeError(
                f"{url}: 「{AGE_RESOURCE}」のリソースが {len(matches)} 件あります"
            )
        if year in sources:
            raise RuntimeError(f"{year} 年の年齢別人口のデータセットが2つあります")
        sources[year] = (matches[0], _resource_download(matches[0], _text(matches[0])))
    return sources


# ---- CSV を読む ----


def _compact(value: str) -> str:
    """空白（全角を含む）をすべて除いた文字列。"""
    return re.sub(r"\s+", "", value)


def _town_name(value: str) -> str:
    """町丁の名前。空白を除き、NFKC で数字を半角にそろえる。「ヶ」と「ケ」の違いなど、ほかの表記は原典のまま残す。"""
    return unicodedata.normalize("NFKC", _compact(value))


def _number(value: str, where: str) -> int:
    """人数・世帯数。空欄や数字以外は原典の読み違いなので止める。"""
    text = unicodedata.normalize("NFKC", value).replace(",", "").strip()
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"{where}: 数値として読めません: {value!r}")
    return int(text)


def _rows(content: bytes, header: list[str], where: str) -> list[list[str]]:
    """CSV を行にする。見出しが想定どおりでなければ止める。空行は読まない。列の数がずれた行は止める。"""
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows or [cell.strip() for cell in rows[0]] != header:
        raise ValueError(
            f"{where}: 見出しが想定と違います: {rows[0] if rows else None}"
        )
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            raise ValueError(f"{where}: {number} 行目の列の数が {len(row)} です: {row}")
    return rows[1:]


def _ward(name: str, where: str) -> str:
    ward = _compact(name)
    if ward not in WARD_CODES:
        raise ValueError(f"{where}: 区として読めません: {name!r}")
    return ward


def _date(value: str, where: str) -> date:
    found = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", value.strip())
    if found is None:
        raise ValueError(f"{where}: 日付として読めません: {value!r}")
    return date(*map(int, found.groups()))


def parse_series(content: bytes, url: str) -> dict[date, list[dict]]:
    """時系列の CSV を 時点 -> 標準キーの行 にする。行の順番は原典の順。

    どの時点も 10 区がそろい、1 区に町丁が 1 つ以上あることを確かめる。人口が男と女の和でない行、
    同じ時点・区・町名の行が 2 つある場合は止める。
    """
    by_date: dict[date, list[dict]] = {}
    seen: set[tuple] = set()
    for line, (
        ward_cell,
        town_cell,
        date_cell,
        total,
        male,
        female,
        households,
    ) in enumerate(_rows(content, _SERIES_HEADER, url), start=2):
        where = f"{url} {line} 行目"
        as_of = _date(date_cell, where)
        ward, town = _ward(ward_cell, where), _town_name(town_cell)
        if not town:
            raise ValueError(f"{where}: 町名が空です")
        counts = [_number(cell, where) for cell in (total, male, female, households)]
        if counts[0] != counts[1] + counts[2]:
            raise ValueError(f"{where}: 人口が男と女の和ではありません: {counts}")
        key = (as_of, ward, town)
        if key in seen:
            raise ValueError(f"{where}: 同じ時点・区・町名の行が2つあります: {key}")
        seen.add(key)
        rows = by_date.setdefault(as_of, [])
        rows.append(
            {
                "year": str(as_of.year),
                "as_of_date": as_of.isoformat(),
                "row_order": len(rows) + 1,
                "city_code": WARD_CODES[ward],
                "city_and_county": ward,
                "row_type": ROW_TOWN,
                "street_address": town,
                "household_total": str(counts[3]),
                "population_total": str(counts[0]),
                "population_male": str(counts[1]),
                "population_female": str(counts[2]),
                "source_url": url,
            }
        )
    if not by_date:
        raise ValueError(f"{url}: 行がありません")
    for as_of, rows in by_date.items():
        wards = {row["city_and_county"] for row in rows}
        if wards != set(WARD_CODES):
            raise ValueError(f"{url} {as_of}: 10区がそろいません: {sorted(wards)}")
    return by_date


def _age_group(label: str, where: str) -> tuple[str, int | None, int | None]:
    """年齢の見出しを (age_group, age_from, age_to) にする。「0」は 0歳、「100~」は 100歳以上、「不詳」は 年齢不詳。"""
    text = unicodedata.normalize("NFKC", label).strip()
    if re.fullmatch(r"\d+", text):
        age = int(text)
        if age >= 100:
            raise ValueError(f"{where}: 100歳以上は「100~」の行です: {label!r}")
        return f"{age}歳", age, age
    found = re.fullmatch(r"(\d+)\s*[~～〜]", text)
    if found:
        return f"{int(found.group(1))}歳以上", int(found.group(1)), None
    if text == "不詳":
        return AGE_UNKNOWN, None, None
    raise ValueError(f"{where}: 年齢として読めません: {label!r}")


def parse_age(content: bytes, year: int, url: str) -> list[dict]:
    """年齢別の CSV を標準キーの行にする。行の順番は、町丁の出てくる順（同じ町丁の行は同じ値）。

    1 つの町丁に 0〜99 歳・100歳以上・年齢不詳の 102 行がそろっていること、年の列が想定の年であること、
    総数が男と女の和であること、10 区がそろうことを確かめる。1 つでも欠ける町丁があれば止める。
    """
    as_of = date(year, 1, 1)
    order: dict[tuple[str, str], int] = {}
    found: dict[tuple[str, str], dict[str, dict]] = {}
    for line, (
        year_cell,
        ward_cell,
        town_cell,
        age_cell,
        total,
        male,
        female,
    ) in enumerate(_rows(content, _AGE_HEADER, url), start=2):
        where = f"{url} {line} 行目"
        if _number(year_cell, where) != year:
            raise ValueError(f"{where}: 年が {year} ではありません: {year_cell!r}")
        ward, town = _ward(ward_cell, where), _town_name(town_cell)
        if not town:
            raise ValueError(f"{where}: 町（丁）字名が空です")
        group, age_from, age_to = _age_group(age_cell, where)
        counts = [_number(cell, where) for cell in (total, male, female)]
        if counts[0] != counts[1] + counts[2]:
            raise ValueError(f"{where}: 総数が男と女の和ではありません: {counts}")
        key = (ward, town)
        order.setdefault(key, len(order) + 1)
        groups = found.setdefault(key, {})
        if group in groups:
            raise ValueError(
                f"{where}: 同じ町丁の同じ年齢の行が2つあります: {key} {group}"
            )
        groups[group] = {"age_from": age_from, "age_to": age_to, "counts": counts}
    if not found:
        raise ValueError(f"{url}: 行がありません")
    wards = {ward for ward, _ in found}
    if wards != set(WARD_CODES):
        raise ValueError(f"{url}: 10区がそろいません: {sorted(wards)}")
    records = []
    for key, groups in found.items():
        if set(groups) != set(AGE_GROUPS):
            missing = sorted(set(AGE_GROUPS) - set(groups))
            raise ValueError(
                f"{url}: {key} の年齢の行がそろいません（足りない: {missing[:5]}）"
            )
        for group in AGE_GROUPS:
            item = groups[group]
            records.append(
                {
                    "year": str(year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": order[key],
                    "city_code": WARD_CODES[key[0]],
                    "city_and_county": key[0],
                    "row_type": ROW_TOWN,
                    "street_address": key[1],
                    "age_group": group,
                    "age_from": ""
                    if item["age_from"] is None
                    else str(item["age_from"]),
                    "age_to": "" if item["age_to"] is None else str(item["age_to"]),
                    "population_total": str(item["counts"][0]),
                    "population_male": str(item["counts"][1]),
                    "population_female": str(item["counts"][2]),
                    "source_url": url,
                }
            )
    return records


# ---- 時点の絞り込みと出力 ----


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。
    全時点の取得は CI の時間とディスクを使いすぎるため。"""
    points = sorted(set(points))
    selected = set()
    for year in range(points[0].year, points[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(points, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    selected.add(points[-1])
    return sorted(selected)


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """ポータルの CSV を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだファイルと取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "csv"
    cache.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).isoformat()

    series_page, series_url = series_source()
    (cache / "series.csv").write_bytes(_get(series_url))
    by_date = parse_series((cache / "series.csv").read_bytes(), series_url)
    points = _select_points(by_date)
    population = [row for as_of in points for row in by_date[as_of]]
    entries = [
        {
            "kind": "population",
            "as_of_date": as_of.isoformat(),
            "page": series_page,
            "url": series_url,
            "fetched_at": fetched_at,
            "status": "downloaded",
            "row_count": len(by_date[as_of]),
        }
        for as_of in points
    ]
    logger.info(f"  population points: {len(points)} ({points[0]} - {points[-1]})")

    ages: list[dict] = []
    sources = age_sources()
    if not sources:
        raise RuntimeError(f"年齢別人口のデータセットが見つかりません: {LIST_URL}")
    for year in sorted(sources):
        page, url = sources[year]
        path = cache / f"age_{year}.csv"
        path.write_bytes(_get(url))
        parsed = parse_age(path.read_bytes(), year, url)
        ages.extend(parsed)
        entries.append(
            {
                "kind": "age",
                "as_of_date": date(year, 1, 1).isoformat(),
                "page": page,
                "url": url,
                "fetched_at": fetched_at,
                "status": "downloaded",
                "row_count": len(parsed),
            }
        )
        logger.info(f"  age {year}-01-01: {len(parsed)} rows")

    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, ages)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows / {len(points)} points")
    logger.info(f"  town_population_by_age: {len(ages)} rows / {len(sources)} points")
