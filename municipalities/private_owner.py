"""Replace personal names in cultural property ownership records."""

import re
from pathlib import Path

ITEM = "cultural_property"
LABEL = "private_owner"
COLUMN = "所有者等"


# Only exact matches can override the default for an unrecognized owner.
_FILE = Path(__file__).with_name("private_owner_terms.txt")
_LINES = [s for s in _FILE.read_text(encoding="utf-8").splitlines() if s and not s.startswith("#")]
_TERMS = frozenset(s for s in _LINES if not s.startswith("+"))
# Places that are also surnames: kept only next to an organization
_PLACES = frozenset(s[1:] for s in _LINES if s.startswith("+"))
_SUFFIXES = tuple("""
    寺 院 社 宮 堂 庵 坊 講 講中 氏子 氏子中 檀中 総代 連中 社中 門中
    市 町 村 区 区内 県 都 府 部落 集落 町内 組 組合 会 會 団 連 一同 地域 有志 共有地
    区長 市長 町長 村長 委員長 班 省 庁 局 課 署 事務所 研究所 役所 役場
    支部 本部 学部 学校 大学 学園 高校 館 舘 園 墓地 機構 法人 センター 連盟 連合 座
    神楽 歌舞伎 文楽 囃子 太鼓 踊 踊り 祭 獅子舞
    ㈱ ㈲ 銀行 店 酒造 工業 建設 鉄道 電力 事業所 営業所 製作所 製造所 出張所
    ホテル ビル 開発 商事 工場 工房 運輸 産業
""".split())
_PREFIX = re.compile(r"(?:[㈱㈲]|(?:株式|有限|合資|合同|合名)会社|"
                     r"(?:NPO|ＮＰＯ|特定非営利活動|宗教|学校|社会福祉|医療|(?:地方)?独立行政|(?:一般|公益)?(?:財団|社団))法人)")
_ROLE = re.compile(r"代表者氏名|代表取締役|代表理事|代表者?|住職|宮司|会長|理事長|保持者(?!会)|当主")
_GENERIC = re.compile(r"個人|[ー－―-]+|(?:個人所有|ほか|他|外)?[\d一二三四五六七八九十]+(?:点|筆|名|人|件|カ院|町|ヵ所)")
_LEGAL = r"[（(](?:株|有|財|社|一財|公財|一社|公社|宗|学|独|共|社福)[）)]"
_SEP = r"及び|および|並びに|[\s、､，,。・･/／:：;；（）()【】「」]"
# Keep reviewed multi-word expressions intact when splitting the other owners.
_PHRASES = "|".join(re.escape(s) for s in sorted(_TERMS) if re.search(_SEP, s))
_PARTS = re.compile(rf"({_PHRASES}|{_LEGAL}|個[ 　]+人|{_SEP})")


def _owner(word: str) -> str:
    if not word or word in _TERMS or _GENERIC.fullmatch(word):
        return word
    # Split before checking the ending: the last organization can follow a name.
    if m := re.fullmatch(r"(.+?)(ほか|他|外)(.*)", word):
        return _owner(m[1]) + m[2] + _owner(m[3])
    if m := re.fullmatch(r"(?:.+家|個人)(\d+戸)", word):
        return "個人" + m[1]
    if role := _ROLE.search(word):
        return _owner(word[:role.start()]) + role[0] + ("個人" if word[role.end():] else "")
    if word.startswith(("所有者", "管理者")):
        return word[:3] + _owner(word[3:])
    # A legal form can start a second owner without punctuation.
    if (legal := _PREFIX.search(word)) and legal.start() and legal.end() < len(word):
        return _owner(word[:legal.start()]) + word[legal.start():]
    # Some given names run directly into an organization. A mountain name or a
    # possessive phrase can instead form part of a preservation society name.
    if m := re.fullmatch(r"(.{2,4}郎)([^の山].*?(?:市|町|寺|神社|保存会|館|株式会社|役場|町内会|組合))", word):
        return "個人" + m[2]
    if m := re.fullmatch(r"(.+?(?:神社|保存会|株式会社))(?:.+郎|個人)", word):
        return m[1] + "個人"
    if re.fullmatch(r"[^\d\s]+\d+(?:[-－]\d+)+", word) or _PREFIX.match(word):
        return word
    if re.fullmatch(r".+保存会\d+名", word):
        return word
    if len(word) > 1 and word.endswith(_SUFFIXES) and not re.fullmatch(r".村", word):
        return word
    if m := re.fullmatch(r"(.+?)(人名共有|寄託|所蔵|保管|管理|所有|共有|等)", word):
        return _owner(m[1]) + m[2]
    return "個人"


def _given(word: str) -> bool:
    """Whether the word after a surname reads as a given name, including one that ends like a municipality."""
    return _owner(word) == "個人" or len(word) == 2 and word.endswith(("市", "村", "町"))


def mask(value: str) -> str:
    """Preserve the source delimiters between distinct owners."""
    end = r"[\s、､，,。・･/／;；（）()]"
    value = re.sub(rf"(?<![一-龥])保持者\s*[:：]\s*(?!{end[:1]}^{end[1:]}*会(?={end}|$)){end[:1]}^{end[1:]}+", "個人", value)
    value = re.sub(r"(?<=\S)[ 　]*[（(](?:雅号|芸名|号|本名|保持者)[^）)]*[）)]", "", value)
    # A place preceding a household belongs to the same private entry.
    value = re.sub(r"(?:^|(?<=[、・,／/\n]))[^\s、・,／/（）()]+(?<!寺)(?<!院)(?<!神社)(?<!会社)(?<!会)"
                   r"[ 　]+[^\s、・,／/（）()]+家(?=$|[、・,／/\n])", "個人", value)
    parts = _PARTS.split(value)
    beside = any(len(w) > 1 and w.endswith(_SUFFIXES) and _owner(w) == w for w in parts[::2])
    for i in range(0, len(parts), 2):
        word = parts[i]
        before = parts[i - 1] if i else ""
        after = parts[i + 1] if i + 1 < len(parts) else ""
        # A legal form belongs to the word before it when nothing follows, otherwise to the word after it
        if re.fullmatch(_LEGAL, after) and not parts[i + 2]:
            continue
        if re.fullmatch(_LEGAL, before) and parts[i - 2] in ("", "個人"):
            continue
        if (before in (" ", "　", ":", "：") and i >= 2 and re.search(rf"(?:{_ROLE.pattern})$", parts[i - 2])
                and word and not word.endswith("会") and word not in _TERMS and not _GENERIC.fullmatch(word)):
            parts[i] = "個人"
            continue
        if i >= 2 and before in (" ", "　") and _PREFIX.fullmatch(parts[i - 2]):
            continue
        if (len(word) == 2 and word.endswith(("村", "町", "市", "宮", "堂", "寺"))
                and after in (" ", "　") and _owner(parts[i + 2]) == "個人" and parts[i + 2] != "個人"):
            parts[i] = "個人"
        elif beside and word in _PLACES and not (after in (" ", "　") and _given(parts[i + 2])):
            continue
        elif len(word) == 2 and word.endswith(("市", "村", "町")) and before in (" ", "　") and parts[i - 2] == "個人":
            parts[i] = "個人"
        else:
            parts[i] = _owner(word)
    result = "".join(parts)
    # Lists and nested parentheses may each expose another pair of private names.
    while True:
        combined = re.sub(r"個人(?:[\s、､，,・･/／;；:：]|及び|および|並びに)*個人", "個人", result)
        combined = re.sub(r"個人[（(]個人([（(][^（）()]*[）)])個人([（(][^（）()]*[）)])[）)]", r"個人\1\2", combined)
        combined = re.sub(r"個人[ 　]*[（(]個人([（(][^（）()]*[）)])?[）)]", r"個人\1", combined)
        if combined == result:
            return result
        result = combined


def hide(item: str, row: dict) -> dict:
    if item != ITEM or not row.get(COLUMN):
        return row
    value = mask(row[COLUMN])
    if value == row[COLUMN]:
        return row
    fixes = row.get("_fixes", [])
    return row | {COLUMN: value, "_fixes": fixes if LABEL in fixes else [*fixes, LABEL]}


def hide_sql(con, query: str, columns: list[str]) -> str:
    """Apply the same rule to previously published city tables."""
    if COLUMN not in columns:
        return query
    if not con.execute("SELECT 1 FROM duckdb_functions() WHERE function_name = 'mask_private_owner'").fetchone():
        con.create_function("mask_private_owner", mask)
    if "corrections" not in columns:
        query = f"SELECT *, []::VARCHAR[] AS corrections FROM ({query})"
    return f"""
        SELECT * EXCLUDE (masked_owner) REPLACE (
            masked_owner AS "{COLUMN}",
            CASE WHEN masked_owner IS DISTINCT FROM "{COLUMN}"
                      AND NOT list_contains(coalesce(corrections, []), '{LABEL}')
                 THEN list_append(coalesce(corrections, []), '{LABEL}')
                 ELSE corrections END AS corrections)
        FROM (SELECT *, mask_private_owner("{COLUMN}") AS masked_owner FROM ({query}))
    """
