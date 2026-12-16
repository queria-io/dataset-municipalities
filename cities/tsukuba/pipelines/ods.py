"""自治体標準オープンデータセットの各一覧を市の HP（main・ods）と CKAN（ckan のアーカイブ）から取得する。

HP はページの URL、CKAN はデータセットの ID で一覧ごとに取得先が決まっている（SOURCES）。
CSV は CP932 で配られているため、取得の時点で UTF-8 に揃える。
"""

from __future__ import annotations

import csv
import datetime
import logging
from pathlib import Path

from openpyxl import load_workbook

from pipelines import source_file
from pipelines.ckan import Resource, download, package_resources
from pipelines.hp import page_resources

logger = logging.getLogger("pipelines.ods")

HP = "https://www.city.tsukuba.lg.jp"

# 一覧ごとの取得先。CKAN は ID、HP はページの URL とファイル名の決まり（ページに別の表のファイルが同居するもの）。
# 市立幼稚園一覧は HP に無く、市立学校の一覧の幼稚園のシートが同じ園を持つ
SOURCES: dict[str, dict[str, tuple[str, str]]] = {
    "ckan": {
        "public_wireless_lan": ("k006_001", ""),
        "fire_hydrant": ("n007_001", ""),
        "polling_place": ("m027_001", ""),
        "care_service": ("o009_001", ""),
        "nursery": ("o019_001", ""),
        "private_kindergarten": ("l012_001", ""),
        "public_kindergarten": ("sirituyoutien", ""),
        "childcare_support": ("o014_001", ""),
        "school": ("l010_001", ""),
        "bicycle_parking": ("j008_001", ""),
        "parking": ("j009_001", ""),
        "open_data_list": ("m009_001", ""),
    },
    "hp": {
        "public_wireless_lan": (f"{HP}/shisei/sns/1006152.html", ""),
        "fire_hydrant": (f"{HP}/1005656/1017656.html", ""),
        "polling_place": (f"{HP}/shisei/senkyo/1002455.html", ""),
        # 高齢者施設一覧が同じページにある
        "care_service": (f"{HP}/kenko_iryo_fukushi/hoken/kaigohoken/1001267.html", "^jigyousyoitirann"),
        "nursery": (f"{HP}/kosodate/kosodate/hoikujo/1005842.html", ""),
        "private_kindergarten": (f"{HP}/shisetsu/gakko/1005665.html", ""),
        "childcare_support": (f"{HP}/kosodate/kosodate/shien/1001133.html", ""),
        # 毎月の児童・生徒数のファイルが同じページに並ぶ
        "school": (f"{HP}/1005656/1012715.html", "schoollist"),
        "bicycle_parking": (f"{HP}/kurashi/kotsu/jitensha/1001481.html", ""),
        "parking": (f"{HP}/kurashi/kotsu/1017010/1001469.html", ""),
        # オープンデータのニーズ調査のファイルが同じページにある
        "open_data_list": (f"{HP}/opendata/1000081/1000082.html", "open_data_list"),
    },
}


def resources(source: str, key: str, fmt: str) -> list[Resource]:
    where, pattern = SOURCES[source][key]
    return page_resources(where, fmt, pattern) if source == "hp" else package_resources(where, fmt)

# 消防水利の CSV は防火水槽と消火栓の 2 本
FIRE_HYDRANT_CSVS = 2

# 投票所一覧は地区ごとにシートが分かれている。このヘッダーで始まるシートだけを読む
# （同じブックに行政区と学区の対応表のシートが同居している）
POLLING_PLACE_HEADER = ["№", "投票区番号", "投票区", "投票所", "投票所住所", "対象地区"]
# 地区は 6 つ（2024年7月時点）。1 つでも様式が変わって読めなくなると、
# その地区の投票所が黙って抜けるので、下回ったら止める
MIN_POLLING_PLACE_SHEETS = 6


def download_public_wireless_lan(source: str, dest: str) -> Path:
    # 時点の違う CSV が並ぶと同じアクセスポイントが二重に入るので、1 件のときだけ取る
    return download_csv(source, "public_wireless_lan", dest)


def download_fire_hydrant(source: str, dest: str) -> list[Path]:
    # 防火水槽と消火栓が別の CSV で載っている。種別は各 CSV の列が持つ。
    # 時点の違う CSV が足されると、raw は glob で読むので同じ水利が二重に入る。
    # 支援系水利番号は元から重複があり一意性のテストで拾えないので、本数で止める
    _clear_csv(Path(dest))
    found = resources(source, "fire_hydrant", "CSV")
    if len(found) != FIRE_HYDRANT_CSVS:
        raise SystemExit(
            f"fire_hydrant: CSV が {len(found)} 件ある ({FIRE_HYDRANT_CSVS} 件のはず)。上流の構成が変わった"
        )
    return download(found, Path(dest), normalize_encoding=True)


def download_polling_place(source: str, dest: str, out: str) -> Path:
    """投票所一覧の XLSX を取得し、地区ごとの表を縦につないだ CSV を `out` に書く。

    1 列目には地区を入れる。合計行などの選別は dbt 側でする。
    CKAN のブックは地区ごとにシートが分かれ、HP のブックは 1 枚のシートに地区名の行と表が繰り返し並ぶ。
    """
    if source == "hp":
        return _polling_place_sections(dest, out)
    return download_xlsx(
        source, "polling_place", dest, out,
        layouts=[[POLLING_PLACE_HEADER]],
        columns=POLLING_PLACE_HEADER,
        min_sheets=MIN_POLLING_PLACE_SHEETS,
        sheet_column="地区",
    )


CARE_SERVICE_HEADER = [
    "No.", "サービスコード", "サービス種類", "介護予防", "総合事業", "介護保険事業所番号", "法人名",
    "事業所名", "電話番号", "FAX番号", "郵便番号", "所在地", "圏域", "定員", "指定年月日", "みなし区分",
]
NURSERY_HEADER = [
    "区分", "種別", "名称", "名称_カナ", "住所", "方書", "経度（世界測地系）", "緯度（世界測地系）",
    "アクセス方法", "定員", "設立年月日", "認可等年月日", "電話", "FAX番号", "法人番号", "団体名",
    "保育年齢", "送迎バス", "利用可能曜日", "利用可能日時特記事項", "開園（平日）",
    "保育標準時間（施設が定める11時間）", "保育標準時間（施設が定める8時間）", "閉園（平日）",
    "開園（土曜日）", "閉園（土曜日）", "一時預かりの有無", "URL", "備考",
]
PRIVATE_KINDERGARTEN_HEADER = [
    "区分", "種別", "名称", "住所", "対象児", "電話番号", "FAX番号", "ホームページ", "バス",
    "経度（世界測地系）", "緯度（世界測地系）",
]
CHILDCARE_SUPPORT_HEADER = ["種別", "名称", "実施日", "実施時間", "住所", "方書", "電話", "経度", "緯度"]
# 学校の種類ごとにシートが分かれている（小学校・中学校・義務教育学校・幼稚園）。
# 幼稚園のシートだけ見出しが「幼稚園名」「通園区域」になっている
SCHOOL_HEADERS = [
    ["学校名", "所在地", "電話番号", "通学区域"],
    ["幼稚園名", "所在地", "電話番号", "通園区域"],
]
SCHOOL_SHEETS = 4
# 見出しが 3 段に組まれている。上の段の見出しは左端のセルにだけ入っていて、
# 下の段の見出しと組み合わせて列の意味が決まる
BICYCLE_PARKING_LAYOUT = [
    ["TX駅", "No", "駐輪場名称", "", "所在地", "駐車区分", "利用時間", "", "", "駐車可能な車両", "",
     "料金", "", "", "", "", "", "供用台数", "", "", "", "", ""],
    ["", "", "", "", "", "", "", "", "", "", "",
     "定期", "", "", "一時", "", "", "定期", "", "", "一時", "", ""],
    ["", "", "", "", "", "", "平日", "土日祝日\n12/29～/31\n1/2～/3", "元旦", "定期", "一時",
     "自転車", "原付", "自動二輪車", "自転車", "原付", "自動二輪車",
     "自転車", "原付", "自動二輪車", "自転車", "原付", "自動二輪車"],
]
BICYCLE_PARKING_COLUMNS = [
    "TX駅", "No", "駐輪場名称", "区画", "所在地", "駐車区分",
    "利用時間_平日", "利用時間_土日祝日・12/29〜12/31・1/2〜1/3", "利用時間_元旦",
    "駐車可能な車両_定期", "駐車可能な車両_一時",
    "料金_定期_自転車", "料金_定期_原付", "料金_定期_自動二輪車",
    "料金_一時_自転車", "料金_一時_原付", "料金_一時_自動二輪車",
    "供用台数_定期_自転車", "供用台数_定期_原付", "供用台数_定期_自動二輪車",
    "供用台数_一時_自転車", "供用台数_一時_原付", "供用台数_一時_自動二輪車",
]
PARKING_HEADER = ["TX駅", "No", "駐輪場名称", "所在地", "駐車区分", "利用時間", "駐車可能な車両", "料金", "供用台数", "備考"]


def _polling_place_sections(dest: str, out: str) -> Path:
    """HP の投票所一覧を読む。地区名だけの行（「筑波地区」）のあとに見出しの行と投票所の行が続く"""
    found = resources("hp", "polling_place", "XLSX")
    if len(found) != 1:
        raise SystemExit(f"hp polling_place: XLSX が {len(found)} 件ある (1 件のはず)。上流の構成が変わった")
    (xlsx,) = download(found, Path(dest) / "polling_place")
    width = len(POLLING_PLACE_HEADER)
    rows: list[list[str]] = []
    regions: list[str] = []
    region = ""
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            for raw in ws.iter_rows(values_only=True):
                cells = [_cell(v) for v in raw[:width]]
                cells += [""] * (width - len(cells))
                if cells[0].endswith("地区") and not any(cells[1:]):
                    region = cells[0]
                    regions.append(region)
                elif cells == POLLING_PLACE_HEADER:
                    continue
                elif region and any(cells):
                    rows.append([region, str(len(rows) + 1), *cells])
    finally:
        wb.close()
    if len(regions) < MIN_POLLING_PLACE_SHEETS:
        raise SystemExit(
            f"hp polling_place: 地区が {len(regions)} しかない ({MIN_POLLING_PLACE_SHEETS} のはず)。上流の様式が変わった"
        )
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["地区", "行", *POLLING_PLACE_HEADER])
        writer.writerows(rows)
    source_file.derive(xlsx, path)
    logger.info("hp polling_place: %d 地区 %d 行", len(regions), len(rows))
    return path


def download_care_service(source: str, dest: str, out: str) -> Path:
    return download_xlsx(source, "care_service", dest, out, layouts=[[CARE_SERVICE_HEADER]], columns=CARE_SERVICE_HEADER)


def download_preschool(source: str, dest: str) -> list[Path]:
    """子育て施設は 4 つのデータセットに分かれて載っている。種類ごとに 1 本ずつ CSV にする。"""
    root = Path(dest)
    return [
        download_xlsx(source, "nursery", str(root / "xlsx"), str(root / "nursery.csv"),
                      layouts=[[NURSERY_HEADER]], columns=NURSERY_HEADER),
        download_xlsx(source, "private_kindergarten", str(root / "xlsx"), str(root / "private_kindergarten.csv"),
                      layouts=[[PRIVATE_KINDERGARTEN_HEADER]], columns=PRIVATE_KINDERGARTEN_HEADER),
        download_xlsx(source, "childcare_support", str(root / "xlsx"), str(root / "childcare_support.csv"),
                      layouts=[[CHILDCARE_SUPPORT_HEADER]], columns=CHILDCARE_SUPPORT_HEADER),
    ] + ([download_csv(source, "public_kindergarten", str(root / "public_kindergarten"))] if source == "ckan" else [])


def download_educational_institution(source: str, dest: str, out: str) -> Path:
    return download_xlsx(
        source, "school", dest, out,
        layouts=[[h] for h in SCHOOL_HEADERS],
        columns=SCHOOL_HEADERS[0],
        min_sheets=SCHOOL_SHEETS,
    )


def download_bicycle_parking(source: str, dest: str, out: str) -> Path:
    return download_xlsx(
        source, "bicycle_parking", dest, out, layouts=[BICYCLE_PARKING_LAYOUT], columns=BICYCLE_PARKING_COLUMNS
    )


def download_parking(source: str, dest: str, out: str) -> Path:
    # HP のブックは備考の列に見出しが無い
    layouts = [[PARKING_HEADER], [PARKING_HEADER[:-1] + [""]]]
    return download_xlsx(source, "parking", dest, out, layouts=layouts, columns=PARKING_HEADER)


def download_open_data_list(source: str, dest: str) -> Path:
    return download_csv(source, "open_data_list", dest)


def _clear_csv(dest: Path) -> None:
    """前回の取得で残った CSV を消す。raw は glob で読むので、時点の違うファイルが残ると二重に入る"""
    for path in dest.glob("*.csv"):
        path.unlink()


def download_csv(source: str, key: str, dest: str) -> Path:
    """CSV が 1 本だけ載っている一覧を取得し、UTF-8 に揃えて `dest` に置く。"""
    _clear_csv(Path(dest))
    found = resources(source, key, "CSV")
    if len(found) != 1:
        raise SystemExit(f"{source} {key}: CSV が {len(found)} 件ある (1 件のはず)。上流の構成が変わった")
    (path,) = download(found, Path(dest), normalize_encoding=True)
    return path


def download_xlsx(
    source: str,
    key: str,
    dest: str,
    out: str,
    *,
    layouts: list[list[list[str]]],
    columns: list[str],
    min_sheets: int = 1,
    sheet_column: str = "シート",
) -> Path:
    """XLSX が 1 本だけ載っているデータセットを取得し、表のシートを縦につないだ CSV を `out` に書く。

    `layouts` はシートの先頭の見出し行の並び（1 行とは限らない）の候補で、どれかに一致した
    シートだけを読む。一致しなくても、1 行の見出しが `columns` の一部の列だけなら列名で読む。見出しの下の行を `columns` の列名で書き出す。1 列目には元のシート名、
    2 列目「行」にはブックの中での通し番号（1 始まり）を入れる。
    一致したシートが `min_sheets` に届かなければ、上流の様式が変わったとして止める。

    XLSX は `dest` の下の一覧ごとのディレクトリに置く。別のデータセットに同じ名前の XLSX があると、
    source_file の記録で取り違える。
    """
    label = f"{source} {key}"
    found = resources(source, key, "XLSX")
    if len(found) != 1:
        raise SystemExit(f"{label}: XLSX が {len(found)} 件ある (1 件のはず)。上流の構成が変わった")
    # 同じ名前のファイルが別の一覧にあっても取り違えないよう、一覧ごとのディレクトリに置く
    (xlsx,) = download(found, Path(dest) / key)

    width = len(columns)
    rows: list[list[str]] = []
    sheets: list[str] = []
    skipped: list[str] = []
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            values = [r for r in ws.iter_rows(values_only=True) if any(v is not None for v in r)]
            # HP のブックは表の上に表題の行を置くことがあるので、見出しを先頭の数行から探す
            start = next(
                (i + len(lo) for i in range(TITLE_ROWS + 1) for lo in layouts if _matches(values[i:], lo)), None
            )
            picks = list(range(width)) if start is not None else _pick_by_name(values, columns)
            if picks is None:
                skipped.append(ws.title)
                continue
            sheets.append(ws.title)
            for row in values[start if start is not None else 1 :]:
                cells = [_cell(row[i]) if i is not None and i < len(row) else "" for i in picks]
                if any(cells):
                    rows.append([ws.title, str(len(rows) + 1), *cells])
    finally:
        wb.close()
    if skipped:
        logger.warning("%s: 表の様式でないシートを読み飛ばした (%s)", label, "、".join(skipped))
    if len(sheets) < min_sheets:
        raise SystemExit(
            f"{label}: 表のシートが {len(sheets)} 枚しかない ({min_sheets} 枚のはず)。上流の様式が変わった"
        )

    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([sheet_column, "行", *columns])
        writer.writerows(rows)
    source_file.derive(xlsx, path)
    logger.info("%s: %d シート %d 行", label, len(sheets), len(rows))
    return path


# 見出しの上に置かれうる表題の行の数（空の行は数えない）
TITLE_ROWS = 2
# HP と CKAN で見出しの言葉だけが違う列。HP の見出しを CKAN の見出しに読み替える
HEADER_ALIASES = {"対象年齢": "対象児"}
# HP のブックが先頭に足している通し番号の列。読み飛ばす
ROW_NUMBER_HEADERS = {"No", "No.", "№"}


def _pick_by_name(values: list[tuple], columns: list[str]) -> list[int | None] | None:
    """見出しが 1 行で、列が `columns` の一部だけのシート（HP の認可保育所等一覧など）を列名で読む。

    見出しのどの列も `columns` にあり（通し番号の列は除く）、`columns` の先頭の列があるときだけ読む。無い列は空欄にする。
    `columns` の各列が見出しの何番目にあるか（無ければ None）を返す。
    """
    if not values:
        return None
    header = [HEADER_ALIASES.get(_cell(v), _cell(v)) for v in values[0]]
    named = [h for h in header if h]
    if columns[0] not in named or any(h not in columns and h not in ROW_NUMBER_HEADERS for h in named):
        return None
    return [header.index(c) if c in header else None for c in columns]


def _matches(values: list[tuple], layout: list[list[str]]) -> bool:
    if len(values) < len(layout):
        return False
    return all(
        [_cell(v) for v in values[i][: len(expected)]] == expected for i, expected in enumerate(layout)
    )


def _cell(value: object) -> str:
    # Excel の日付・時刻はそのまま str にすると秒や 00:00:00 が付くので、定義書の書き方に寄せる
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.time):
        return value.strftime("%H:%M")
    # 整数のセルが 120.0 のような小数で返ることがある
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value).strip()
