"""The definitions of the standard datasets as SHACL shapes, and a check of rows against them.

The shapes are written from items/<item>.columns.csv: a required column must have a value on every row, and a column
whose format the definition names must match it. The columns of the definitions have no official IRIs yet, so the
shapes use the provisional namespace below.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import cache
from urllib.parse import quote, unquote

from pyshacl import validate
from rdflib import RDF, Graph, Literal, Namespace, URIRef

BASE = "https://example.org/ods/"  # provisional: the definitions do not give their columns IRIs

LG_CODE = r"^[0-9]{6}$"
DECIMAL = r"^-?[0-9]+(\.[0-9]+)?$"

# The definition's format, by the start of its text, and the pattern a value must match
FORMATS = (
    ("文字列（半角数字）", r"^[0-9]+$"),
    ("数値（半角数字）", DECIMAL),
    ("数値", DECIMAL),
    ("文字列（半角英数字）", r"^[!-~]+$"),
    ("文字列（半角文字）", r"^[ -~]+$"),
    ("文字列（半角英字）", r"^[ -~]+$"),
    # Brackets, digits and Latin letters occur in names; half-width kana, hiragana and kanji are what the format rules out
    ("文字列（全角カナ）", r"^[^ｦ-ﾟぁ-ゖ㐀-鿿]+$"),
    ("日付（YYYY-MM-DD）", r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    ("時刻", r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
    ("URI", r"^https?://\S+$"),
    ("0か1", r"^[01]$"),
    ("空または0以上の整数", r"^[0-9]+$"),
)

# Columns whose meaning fixes a stricter pattern than their format
COLUMNS = {
    "全国地方公共団体コード": LG_CODE,
    "所在地_全国地方公共団体コード": LG_CODE,
    "緯度": DECIMAL,
    "経度": DECIMAL,
    "法人番号": r"^[0-9]{13}$",
}

# A local government code's sixth digit is a check digit of the first five. The rows whose code breaks it are the
# targets of a shape that allows the column no value, so one query finds them all.
CHECK_DIGIT = """
SELECT ?this WHERE {{
  ?this <{path}> ?value .
  FILTER(REGEX(?value, "^[0-9]{{6}}$"))
  BIND(6 * xsd:integer(SUBSTR(?value, 1, 1)) + 5 * xsd:integer(SUBSTR(?value, 2, 1))
     + 4 * xsd:integer(SUBSTR(?value, 3, 1)) + 3 * xsd:integer(SUBSTR(?value, 4, 1))
     + 2 * xsd:integer(SUBSTR(?value, 5, 1)) AS ?sum)
  BIND(11 - ?sum + 11 * xsd:integer(FLOOR(?sum / 11)) AS ?check)
  FILTER(xsd:integer(SUBSTR(?value, 6, 1)) != ?check - 10 * xsd:integer(FLOOR(?check / 10)))
}}"""


def namespace(item_id: str) -> Namespace:
    return Namespace(f"{BASE}{item_id}#")


def term(item_id: str, column: str) -> URIRef:
    """The column's IRI. An IRI may hold Japanese as it is, so only ASCII outside the unreserved set is encoded."""
    return namespace(item_id)["".join(c if ord(c) > 127 else quote(c, safe="-._~()") for c in column)]


def pattern(column: dict) -> str | None:
    if column["name"] in COLUMNS:
        return COLUMNS[column["name"]]
    return next((p for start, p in FORMATS if column["format"].startswith(start)), None)


def _literal(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"""{escaped}"""' if "\n" in text else f'"{escaped}"'


def _property(item_id: str, column: dict) -> str:
    keys = [f"sh:path <{term(item_id, column['name'])}>", f"sh:name {_literal(column['name'])}", "sh:maxCount 1"]
    if column["requirement"] == "必須":
        keys.append("sh:minCount 1")
    if p := pattern(column):
        keys.append(f"sh:pattern {_literal(p)}")
    return "[ " + " ; ".join(keys) + " ]"


def _check_digit(item_id: str, n: int, column: str) -> str:
    query = CHECK_DIGIT.format(path=term(item_id, column))
    return "\n".join([
        f"ods:CheckDigit{n} a sh:NodeShape ;",
        f"  sh:target [ a sh:SPARQLTarget ; sh:prefixes ods:Prefixes ; sh:select {_literal(query)} ] ;",
        f"  sh:property [ sh:path <{term(item_id, column)}> ; sh:maxCount 0 ; sh:message {_literal('検査数字が合いません')} ] .",
    ])


def shapes(item: dict, columns: list[dict]) -> str:
    """The item's shapes in Turtle: one property shape per column of the definition, and one shape per column of
    local government codes for the check digit."""
    item_id = item.get("id", "")
    codes = [c["name"] for c in columns if COLUMNS.get(c["name"]) == LG_CODE]
    return "\n".join([
        "@prefix sh: <http://www.w3.org/ns/shacl#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        f"@prefix ods: <{namespace(item_id)}> .",
        "",
        "ods:Shape a sh:NodeShape ;",
        f"  sh:name {_literal(item.get('name', item_id))} ;",
        "  sh:targetClass ods:Record ;",
        "  sh:property " + " ,\n    ".join(_property(item_id, c) for c in columns) + " .",
        "",
        "ods:Prefixes sh:declare [ sh:prefix \"xsd\" ; sh:namespace \"http://www.w3.org/2001/XMLSchema#\"^^xsd:anyURI ] .",
        "",
        *[_check_digit(item_id, n, c) + "\n" for n, c in enumerate(codes, 1)],
    ])


def graph(item_id: str, records: list[dict]) -> Graph:
    """The rows as RDF: one node per row, one value per non-empty column."""
    ns = namespace(item_id)
    g = Graph()
    for n, record in enumerate(records):
        row = URIRef(f"urn:row:{n}")
        g.add((row, RDF.type, ns.Record))
        for column, value in record.items():
            if not column.startswith("_") and value.strip():
                g.add((row, term(item_id, column), Literal(value.strip())))
    return g


RESULTS = """
PREFIX sh: <http://www.w3.org/ns/shacl#>
SELECT ?path ?component ?shape (COUNT(DISTINCT ?row) AS ?rows) WHERE {
  ?result a sh:ValidationResult ; sh:focusNode ?row ; sh:sourceConstraintComponent ?component ;
    sh:sourceShape ?property ; sh:resultPath ?path .
  ?shape sh:property ?property .
} GROUP BY ?path ?component ?shape"""

KINDS = {"MinCountConstraintComponent": "empty", "PatternConstraintComponent": "format",
         "MaxCountConstraintComponent": "repeated"}


def _kind(component, shape) -> str:
    return "check_digit" if "#CheckDigit" in str(shape) else KINDS[str(component).split("#", 1)[1]]


def validate_rdf(item: dict, columns: list[dict], records: list[dict]) -> Counter:
    """The number of rows that break each rule, by (column, kind of rule), from pySHACL. Slow; the tests use it to
    confirm that check() reads the shapes the same way."""
    shape = Graph().parse(data=shapes(item, columns), format="turtle")
    _, report, _ = validate(graph(item["id"], records), shacl_graph=shape, advanced=True)
    return Counter({
        (unquote(str(path).split("#", 1)[1]), _kind(component, shape_iri)): int(rows)
        for path, component, shape_iri, rows in (report + shape).query(RESULTS)
    })


@dataclass(frozen=True)
class Rule:
    column: str
    required: bool
    pattern: re.Pattern | None
    check_digit: bool


RULES = """
PREFIX sh: <http://www.w3.org/ns/shacl#>
SELECT ?name ?min ?pattern (BOUND(?digit) AS ?check) WHERE {
  ?shape sh:targetClass ?class ; sh:property ?p .
  ?p sh:path ?path ; sh:name ?name .
  OPTIONAL { ?p sh:minCount ?min }
  OPTIONAL { ?p sh:pattern ?pattern }
  OPTIONAL { ?digit sh:target/a sh:SPARQLTarget ; sh:property/sh:path ?path }
}"""


@cache
def rules(text: str) -> list[Rule]:
    """The rules of each column, read from the shapes in Turtle."""
    return [
        Rule(str(name), bool(minimum) and int(minimum) > 0, re.compile(str(p)) if p else None, bool(check))
        for name, minimum, p, check in Graph().parse(data=text, format="turtle").query(RULES)
    ]


def _candidate(value: str) -> str:
    """The value Queria would write: width and full-width digits unified, a one-digit hour padded."""
    v = unicodedata.normalize("NFKC", value).strip()
    return f"0{v}" if re.fullmatch(r"[0-9]:[0-5][0-9]", v) else v


@dataclass(frozen=True)
class Finding:
    row: int
    column: str
    kind: str  # empty, format or check_digit
    fix: str | None  # a value that follows the rule, when Queria can derive one


def _findings(rule: Rule, values: list[str]):
    for n, v in enumerate(values):
        if rule.required and v == "":
            yield Finding(n, rule.column, "empty", None)
        elif rule.pattern and v and not rule.pattern.search(v):
            c = _candidate(v)
            yield Finding(n, rule.column, "format", c if rule.pattern.search(c) else None)
        elif rule.check_digit and re.fullmatch(r"[0-9]{6}", v) and _with_check_digit(v[:5]) != v:
            yield Finding(n, rule.column, "check_digit", None)


def findings(item: dict, columns: list[dict], records: list[dict]) -> list[Finding]:
    """Each value that breaks a rule of the item's shapes. The rules are read from the shapes and matched
    directly; pySHACL gives the same counts (validate_rdf)."""
    if not columns:
        return []
    return [f for rule in rules(shapes(item, columns))
            for f in _findings(rule, [r.get(rule.column, "").strip() for r in records])]


def check(item: dict, columns: list[dict], records: list[dict]) -> Counter:
    """The number of rows that break each rule, by (column, kind of rule, whether Queria can derive a value)."""
    return Counter((f.column, f.kind, f.fix is not None) for f in findings(item, columns, records))


def _with_check_digit(code5: str) -> str:
    total = sum(int(d) * w for d, w in zip(code5, (6, 5, 4, 3, 2)))
    return code5 + str((11 - total % 11) % 10)
