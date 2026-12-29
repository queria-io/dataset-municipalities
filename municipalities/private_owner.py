"""Replace personal names in cultural property ownership records."""

import re

ITEM = "cultural_property"
LABEL = "private_owner"
COLUMN = "所有者等"


# Match a whole owner, not a character inside a surname. Unknown owners are private.
_SUFFIXES = tuple("""
    寺 院 社 宮 堂 庵 坊 講 講中 氏子 氏子中 檀中 総代 連中 社中 太鼓中 門中 講員 檀徒 壇徒 講仲 講睦
    権現 大神 御嶽 聖天 講衆 宗派 教校 本山 末寺 境内 神社舞子 神社氏中
    市 町 村 区 県 都 府 部落 集落 町内 組 組合 会 會 団 連 一同 地域 地域共有 有志 仲間 総持 住民共有 共有地
    町有 地区有 区有 有林 部落有 自治会長 町内会長 区長 市長 町長 村長 委員長 班 保存会内 保存会員
    省 庁 局 課 署 署長 事務所 研究所 管理所 役所 役場 裁判所 刑務所 天文台 事業管理者 墓地管理者 共同管理者
    支部 本部 学部 学校 大学 学園 高校 文化部 整備部 総務部 整備室 事業部 芸能部 青年部 保存部
    館 舘 園 墓地 機構 法人 センター 連盟 連合 座 保存団体 倶楽部 俱楽部 広場
    神楽 歌舞伎 文楽 囃子 ばやし 太鼓 踊 踊り 祭 行事 獅子舞 獅子躍 山車人形 祭礼 舞楽 獅子 人形芝居 舞踊 芸能 御輿 山車
    ㈱ ㈲ 銀行 店 酒造 工業 建設 鉄道 電力 商工会議所 事業所 営業所 製作所 製造所 造船所 鋳造所 鉄工所 発電所 醸造所 出張所 事業場 漁協 農協
    新聞 セメント ホテル ビル 本舗 ランド 開発 興業 毛織 軌道 交通 事業 商事 商工 牧場 劇場 工場 工房 旅荘 旅宿
    ビューロー プランニング ハウス コーポレーション プロパティ サポート 運輸 産業 製薬 製造 運営
""".split())
_PREFIX = re.compile(r"(?:[㈱㈲]|(?:株式|有限|合資|合同|合名)会社|"
                     r"(?:NPO|ＮＰＯ|特定非営利活動|宗教|学校|社会福祉|医療|独立行政|(?:一般|公益)?(?:財団|社団))法人)")
_GENERIC = re.compile(
    r"国|市|県|府|町|村|区|個人|不詳|不明|非公開|なし|無し|無|所有|管理|共有|寄託|保管|所有者等?|管理者|団体"
    r"|官有地|国有地|民有地|公有地|境内地|墓地|土地|建物|一部|民間|法人|企業|法人企業|特定なし|個人所有|共同管理"
    r"|管理団体|保持団体|伝承団体|保護団体|技術保持者|保持者|所有者名|所管|代表理事|構成員|世話人|氏子一同"
    r"|共有者代表|有志|一部寄託|一部民有地|門中所有|座員|右代表者|天神|委託管理|土地所有者|保有者|個人蔵|地域共有"
    r"|刀匠名|雅号|伝承|氏子中|氏子代表|講中|講員|会|寺|神社|法人名|個人所有者"
    r"|代表者?|住職|宮司|氏子|総代|区長|会長|[ー－―-]+|(?:ほか|他|外|等)?[\d一二三四五六七八九十]+[名人]|ほか|他|外|等"
)
# Parenthesized legal forms belong to the company next to them.
_LEGAL = r"[（(](?:株|有|財|社|一財|公財|一社|公社|宗|学|独|社福)[）)]"
_SEPARATOR = re.compile(rf"({_LEGAL}|及び|および|並びに|[\s、､，,。・･/／:：;；（）()【】「」])")
_NOTE = re.compile(r"(.+?)(?:寄託資料|寄託|所蔵|保管|管理|所有|共有|代表|会長|住職|宮司|氏子代表|氏子一同|氏子|総代)")
_OTHERS = re.compile(r"(.+?)(ほか|他|外|等)((?:[\d一二三四五六七八九十]+[名人])?)")


def _owner(word: str) -> str:
    # A bare two-character surname ending in 村 is ambiguous.
    if re.fullmatch(r".村", word):
        return "個人"
    if role := re.fullmatch(r"(.+?(?:神社|寺|院|保存会|会社))(住職|宮司|代表取締役|代表者?|会長)(.+)", word):
        return role[1] + role[2] + "個人"
    # Some owners are preceded by a location with a block and lot number.
    if re.fullmatch(r"[^\d\s]+\d+(?:[-－]\d+)+", word):
        return word
    if not word or _GENERIC.fullmatch(word) or _PREFIX.match(word):
        return word
    if len(word) > 1 and word.endswith(_SUFFIXES):
        return word
    if re.fullmatch(r".+(?:保存会|博物館)(?:ほか|他)?[\d一二三四五六七八九十]+(?:名|ヵ所|か所)", word):
        return word
    if match := re.fullmatch(r"(.+神社)(.+)", word):
        return match[1] + _owner(match[2])
    if word.startswith(("所有者", "管理者")) and len(word) > 3:
        return word[:3] + _owner(word[3:])
    if match := _OTHERS.fullmatch(word):
        return _owner(match[1]) + match[2] + match[3]
    if (match := _NOTE.fullmatch(word)) and _owner(match[1]) == match[1]:
        return word
    return "個人"


def mask(value: str) -> str:
    """Keep separators between distinct owners and combine consecutive private names."""
    value = re.sub(r"(?<![一-龥])保持者\s*[:：]\s*", "", value)
    value = re.sub(r"(?<=\S)[（(](?:雅号|芸名|号|本名|保持者)[^）)]*[）)]", "", value)
    parts = _SEPARATOR.split(value)
    for i in range(0, len(parts), 2):
        word = parts[i]
        if not word:
            continue
        before = parts[i - 1] if i else ""
        after = parts[i + 1] if i + 1 < len(parts) else ""
        if re.fullmatch(_LEGAL, before) or re.fullmatch(_LEGAL, after):
            continue
        # A middle dot can be part of a registered company name.
        if before == "・" and re.fullmatch("[ァ-ヶー]+", word) and (
            _PREFIX.match(parts[i - 2]) or (i >= 3 and re.fullmatch(_LEGAL, parts[i - 3]))
        ):
            continue
        if after == "・" and re.fullmatch("[ァ-ヶー]+", word) and parts[i + 2].endswith(("㈱", "㈲")):
            continue
        if i >= 2 and before in (" ", "　") and _PREFIX.fullmatch(parts[i - 2]):
            continue
        if after in (" ", "　") and word.endswith("宗") and parts[i + 2].endswith(("寺", "院")):
            continue
        # A short surname preceding a given name can end like a municipality.
        if (len(word) == 2 and word.endswith(("村", "町", "市", "宮", "堂", "寺"))
                and after in (" ", "　")
                and _owner(parts[i + 2]) == "個人" and parts[i + 2] != "個人"):
            parts[i] = "個人"
        else:
            parts[i] = _owner(word)
    result = "".join(parts)
    # Lists and nested parentheses may each expose another pair of private names.
    while True:
        combined = re.sub(r"個人(?:[\s、､，,・･/／;；:：]|及び|および|並びに)*個人", "個人", result)
        combined = re.sub(r"個人[ 　]*[（(]個人[）)]", "個人", combined)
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
