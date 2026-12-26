"""Write names.csv: the Queria dataset name of every municipality.

A dataset name cannot change once it is published, so names.csv is kept in the
repository and only grows. The name is the label after city./town./vill. in the
official site's domain; where two municipalities would share a name, both get the
prefecture's label in front. names_manual.csv gives the names this rule cannot.
A prefecture's name is pref_ and the prefecture in romaji (pref_tokyo), so that it takes
no municipality's name.
The governments and their sites come from the official_sites dataset.
"""

import csv
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from municipalities import governments, registry  # noqa: E402
from municipalities.judge import check_digit  # noqa: E402

LABEL = re.compile(r"^(?:www\d?\.)?(city|town|vill|village|ward)\.([a-z0-9-]+)\.")
NAME = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


def label(url: str, pattern: re.Pattern, group: int = 1) -> str | None:
    m = pattern.match(urlparse(url or "").netloc)
    return m and m.group(group).replace("-", "_")


def read(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


PREFECTURES = dict(zip(
    "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 "
    "新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 "
    "奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 "
    "熊本県 大分県 宮崎県 鹿児島県 沖縄県".split(),
    "hokkaido aomori iwate miyagi akita yamagata fukushima ibaraki tochigi gunma saitama chiba tokyo kanagawa "
    "niigata toyama ishikawa fukui yamanashi nagano gifu shizuoka aichi mie shiga kyoto osaka hyogo "
    "nara wakayama tottori shimane okayama hiroshima yamaguchi tokushima kagawa ehime kochi fukuoka saga nagasaki "
    "kumamoto oita miyazaki kagoshima okinawa".split(),
))


def prefectures() -> list[dict]:
    return [{"lg_code": check_digit(f"{i:02d}000"), "name": name, "prefecture": name, "dataset": f"pref_{roman}"}
            for i, (name, roman) in enumerate(PREFECTURES.items(), 1)]


def _spread(names: dict[str, str], extra) -> dict[str, str]:
    """Give the names shared by more than one municipality the extra part."""
    counts = Counter(names.values())
    return {code: extra(code, n) if n and counts[n] > 1 else n for code, n in names.items()}


def names(sites: list[dict], manual: dict[str, str], kept: dict[str, str]) -> list[dict]:
    cities = {s["lg_code"]: s for s in sites if not registry.is_prefecture(s["lg_code"])}
    fixed = manual | kept
    # The rule first; fixed names take part so that a new name never takes one of them
    ruled = {code: fixed.get(code) or label(s["website_url"], LABEL, 2) for code, s in cities.items()}
    # Same name in two prefectures (府中市): prefecture in front. Same in one (釧路市・釧路町): city / town / vill after
    ruled = _spread(ruled, lambda c, n: n if c in fixed else f"{PREFECTURES[cities[c]['prefecture']]}_{n}")
    ruled = _spread(ruled, lambda c, n: n if c in fixed else f"{n}_{label(cities[c]['website_url'], LABEL, 1)}")
    rows = sorted(prefectures() + [
        {"lg_code": code, "name": s["name"], "prefecture": s["prefecture"], "dataset": ruled[code] or ""}
        for code, s in cities.items()
    ], key=lambda r: r["lg_code"])
    taken = Counter(r["dataset"] for r in rows if r["dataset"])
    bad = [r for r in rows if r["dataset"] and (taken[r["dataset"]] > 1 or not NAME.match(r["dataset"]))]
    if bad:
        raise SystemExit(f"names that collide or break the rule: {bad[:5]}")
    return rows


def main() -> None:
    manual = {r["lg_code"]: r["dataset"] for r in read("names_manual.csv")}
    # A name already in names.csv stays as it is
    try:
        kept = {r["lg_code"]: r["dataset"] for r in read("names.csv") if r["dataset"]}
    except FileNotFoundError:
        kept = {}
    rows = names(governments.read(), manual, kept)
    with open("names.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["lg_code", "name", "prefecture", "dataset"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{sum(bool(r['dataset']) for r in rows)} / {len(rows)} named")


if __name__ == "__main__":
    main()
