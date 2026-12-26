"""Count review candidates on one municipality's normalized rows, without changing them."""

import re
import unicodedata
from collections import Counter
from datetime import date, datetime

from municipalities import judge

PUBLISHERS = ("全国地方公共団体コード", "情報の管理主体_全国地方公共団体コード", "local_government_code")
POPULATION = {
    "population": ("調査年月日", "地域名", ("総人口", "男性", "女性")),
    "town_population": ("reference_date", "area_name", ("population", "households")),
}
MISSING = {"", "-", "−", "―", "—", "…", "...", "x", "*", "**", "***", "秘匿", "非公表", "非公開", "不詳", "該当なし", "未調査"}
STOPPED = {
    "提供終了", "提供停止", "配布終了", "配布停止", "公開終了", "公開停止", "掲載終了",
    "掲載停止", "更新終了", "更新停止", "廃止", "終了", "停止", "一時停止", "非公開",
    "withdrawn", "discontinued", "retired", "suspended",
}
HEADERS = {("計", "男", "女"), ("地区計", "地区計", "地区計"), ("総人口", "男性", "女性")}


def _text(value) -> str:
    return "" if value is None else unicodedata.normalize("NFKC", str(value)).strip()


def _date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(judge._fix_date(_text(value)))
    except ValueError:
        return None


def _count(value: str) -> int | None:
    # Reject fractions, malformed separators, suppression marks and excessively long strings.
    if len(value) <= 32 and re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.0+)?", value):
        return int(value.partition(".")[0].replace(",", ""))
    return None


def _population_checks(rows, fields, modified, counts):
    day, name, columns = fields
    areas = Counter()
    latest = None
    for row in rows:
        when, area = _date(row.get(day)), judge.normalize(_text(row.get(name)))
        if when:
            latest = max(latest, when) if latest else when
            if area:
                areas[when, area] += 1
        if not all(c in row for c in columns):
            continue
        values = tuple(_text(row[c]) for c in columns)
        counts["OP-16"] += int(any(v.lower() in MISSING for v in values))
        if len(columns) == 3:
            total, male, female = map(_count, values)
            if total is not None and male is not None and female is not None:
                counts["OP-13"] += int(total != male + female)

    if areas:
        # Include both rows in a pair. Codes may distinguish names that would collide in a join.
        counts["OP-11"] = sum(n for n in areas.values() if n > 1)
    if latest and (updated := _date(modified)):
        # A table-level observation, not a claim that historical data is out of date.
        counts["OP-17"] = int((updated - latest).days > judge.STALE_DAYS)


def _catalog_checks(row, contacts, counts):
    # A missing entry in this inventory need not be missing on the website.
    frequency, updated = "データセット_更新頻度", "データセット_最終更新日"
    if frequency in row and updated in row:
        counts["OP-02"] += int(not _text(row[frequency]) or not _text(row[updated]))
    if "ファイル_ライセンス" in row:
        counts["OP-03"] += int(not _text(row["ファイル_ライセンス"]) and not _text(row.get("ファイル_利用規約")))
    status = judge.normalize(_text(row.get("ファイル_ステータス"))).lower()
    if status:
        counts["OP-22"] += int(status in STOPPED)
    if contacts:
        counts["OP-23"] += int(not any(_text(row.get(c)) for c in contacts))


def _template(row, name, population):
    # A single heading or masked name in isolation can be genuine.
    if population:
        values = tuple(_text(row.get(c)) for c in ("総人口", "男性", "女性"))
        if values in HEADERS or sum("記載" in v for v in values) >= 2:
            return "OP-09"
    title = _text(row.get(name))
    if title == name and any(key != name and _text(row[key]) == key for key in row):
        return "OP-09"
    if judge.MASK.match(title) and any(
        judge.MASK.search(_text(row.get(c))) for c in ("地方公共団体名", "所在地_連結表記", "連結表記")
    ):
        return "OP-12"
    return None


def check(item: dict, code: str, rows: list[dict], *, modified=None) -> dict[str, int]:
    """Zero means checked, absent means no suitable evidence. Return counts only.

    The input may be a published ODS table or rows from judge.Result. The same
    rules apply even when the old file, raw cells or correction labels are gone.
    """
    if not rows:
        return {}
    counts = Counter()
    item_id = item["id"]
    name = item.get("row_name", "地域名" if item_id == "population" else "名称")
    population = POPULATION.get(item_id)
    # Normalized rows within one table share the same schema.
    schema = rows[0]
    publisher = next((key for key in PUBLISHERS if key in schema), None)
    hazards = [key for key in schema if key.startswith("災害種別_")] if item_id == "evacuation_space" else []
    contacts = [key for key in schema if key.startswith("データセット_連絡先")]
    coordinates = next((pair for pair in (("緯度", "経度"), ("latitude", "longitude"))
                        if all(key in schema for key in pair)), None)
    templates = name in schema or item_id == "population" and "総人口" in schema
    data = []
    if templates:
        counts["OP-09"] = 0
        if name in schema and any(k in schema for k in ("地方公共団体名", "所在地_連結表記", "連結表記")):
            counts["OP-12"] = 0
    for row in rows:
        if templates and (template := _template(row, name, item_id == "population")):
            counts[template] += 1
            continue
        if publisher:
            actual = _text(row.get(publisher))
            if actual == code or judge.valid_lg_code(actual):
                counts["OP-05"] += int(actual != code)
        if hazards:
            # Missing hazard classifications warrant a check of the table's scope.
            counts["OP-06"] += int(not any(_text(row.get(c)) for c in hazards))
        if coordinates:
            counts["OP-14"] += int(not any(_text(row.get(key)) for key in coordinates))
        if population:
            data.append(row)
        elif item_id == "open_data_list":
            _catalog_checks(row, contacts, counts)
    if population:
        _population_checks(data, population, modified, counts)
    return dict(counts)
