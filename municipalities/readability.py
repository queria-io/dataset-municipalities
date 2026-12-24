"""Score a published file with harunobu, Digital Agency's checker of its machine readability rules.

harunobu (https://github.com/digital-go-jp/machine_readability_rule) checks an Excel or CSV file against
the rules for administrative data and scores each level (1 to 3) out of 100. Only its deterministic
rules run: HARUNOBU_AI_DISABLED turns its AI completion off, which it would otherwise use whenever
an AI client package happens to be installed.

harunobu scores a file with several sheets or tables by counting each table's results, so the same
broken rule takes points off once for each table. The score is kept as harunobu gives it, while the
counts of rules beside it are counted once for each rule of the file.

The places where a rule is broken, on the tables where it did not pass, are kept for the first
VIOLATIONS_KEPT of each rule of the file, so that a reader can find them in the file. The count beside
the rule is of all of them.

A rule harunobu could not run (confidence 0) is left out of the level's score, so a file that breaks
many rules may score higher than one that breaks few. The number of rules not run is kept beside
each score so that a reader can tell.
"""

import logging
import os
import resource
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# The formats harunobu reads. XLS (the old Excel format) is not among them
SUFFIXES = {"CSV": ".csv", "XLSX": ".xlsx"}
# A larger file is not scored, so one file cannot hold up the build of a municipality
MAX_BYTES = 30 * 1024 * 1024
# harunobu can take more than 12 GB for a small file. Beyond this the file is left unscored, before
# the build runs out of the memory of the machine (16 GB in GitHub Actions)
MAX_MEMORY = 8 * 1024 ** 3
LEVELS = (1, 2, 3)
# The places kept for each rule of a file. The rule's count of violations is of all of them
VIOLATIONS_KEPT = 20


@dataclass(frozen=True)
class Level:
    level: int
    score: int | None  # None when no rule of the level ran
    passed: int
    total: int  # the rules that ran on some table of the file
    not_run: int
    forced_zero: bool


@dataclass(frozen=True)
class Rule:
    rule_id: str  # L1-01 and so on
    level: int
    run: bool
    passed: bool
    severity: str
    violations: int


@dataclass(frozen=True)
class Violation:
    rule_id: str
    sheet: str | None  # None in a CSV file, which has no sheets
    cell_range: str  # A1 notation, such as D22 or A1:A5
    description: str  # harunobu's own words, in Japanese


@dataclass(frozen=True)
class Score:
    levels: list[Level]
    rules: list[Rule]
    violations: list[Violation]


@contextmanager
def memory_limit(size: int):
    """Raise MemoryError when the block takes more than the size in addition to what is in use."""
    if not sys.platform.startswith("linux"):  # macOS does not enforce the limit
        yield
        return
    pages = int(Path("/proc/self/statm").read_text().split()[0])
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = pages * resource.getpagesize() + size
    resource.setrlimit(resource.RLIMIT_AS, (min([limit, *(x for x in (soft, hard) if x != resource.RLIM_INFINITY)]), hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_AS, (soft, hard))


def score(data: bytes, format: str) -> Score | None:
    """The file's scores, or None when harunobu does not read its format or could not read it."""
    suffix = SUFFIXES.get(format)
    if suffix is None or len(data) > MAX_BYTES:
        return None
    os.environ["HARUNOBU_AI_DISABLED"] = "1"
    from harunobu.core.analyzer import analyze
    from harunobu.core.models import Config
    from harunobu.core.scorer import LevelScorer

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / f"file{suffix}"
        path.write_bytes(data)
        try:
            with memory_limit(MAX_MEMORY):
                analysis = analyze(path, Config(mode="thorough"))
                scoring = LevelScorer().score_analysis(analysis)
        except Exception as e:  # a file harunobu cannot read is left unscored, not fatal to the build
            log.warning("harunobu could not score the file (%s: %s)", type(e).__name__, e)
            return None
    rules = merge(
        (rule_id, level, result.confidence > 0, result.passed, result.effective_severity.name.lower(),
         len(result.violations))
        for sheet in analysis.sheets for table in sheet.tables
        for level, results in ((1, table.mr_result.level1), (2, table.mr_result.level2),
                               (3, table.mr_result.level3))
        for rule_id, result in results.items()
    )
    violations = kept_violations(
        (rule_id, None if format == "CSV" else v.sheet, v.cell_range, v.description)
        for sheet in analysis.sheets for table in sheet.tables
        for results in (table.mr_result.level1, table.mr_result.level2, table.mr_result.level3)
        for rule_id, result in results.items() if result.confidence > 0 and not result.passed
        for v in result.violations
    )
    levels = []
    for n in LEVELS:
        s = scoring.get(n)
        of_level = [r for r in rules if r.level == n]
        levels.append(Level(
            n, s.score if s else None, sum(r.run and r.passed for r in of_level),
            sum(r.run for r in of_level), sum(not r.run for r in of_level), bool(s and s.forced_zero),
        ))
    return Score(levels, rules, violations)


def kept_violations(places) -> list[Violation]:
    """The first VIOLATIONS_KEPT places of each rule, in the order harunobu gives them."""
    kept: dict[str, list[Violation]] = {}
    for rule_id, sheet, cell_range, description in places:
        of_rule = kept.setdefault(rule_id, [])
        if len(of_rule) < VIOLATIONS_KEPT:
            of_rule.append(Violation(rule_id, sheet, cell_range, description))
    return [v for rule_id in sorted(kept) for v in kept[rule_id]]


def merge(results) -> list[Rule]:
    """One rule result for the file from the results of each table (a sheet may hold several).

    A rule ran when it ran on some table, and passed when it passed on every table it ran on.
    """
    tables: dict[str, list[tuple]] = {}
    for rule_id, level, run, passed, severity, violations in results:
        tables.setdefault(rule_id, []).append((level, run, passed, severity, violations))
    rules = []
    for rule_id, of_rule in sorted(tables.items()):
        ran = [t for t in of_rule if t[1]]
        failed = [t for t in ran if not t[2]]
        rules.append(Rule(
            rule_id, of_rule[0][0], bool(ran), bool(ran) and not failed,
            (failed or ran or of_rule)[0][3], sum(t[4] for t in of_rule),
        ))
    return rules
