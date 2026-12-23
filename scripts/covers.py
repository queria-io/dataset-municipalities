"""市区町村のデータセットのカードの絵（cities/<データセット>/cover.png）を、市区町村の形で描く。

形は国土数値情報の行政区域（Queria の nlftp.boundary.municipalities_wards_merged）。市章は使わない
（使用に申請を求める自治体があり、公式のページに見えるため）。大きさは他のデータセットの
cover.png と同じ 1152×192 で、真ん中に形を置く。

    uv run python scripts/covers.py [データセット ...]

引数が無ければ municipalities.csv の全市区町村を描く。描いたあとに scripts/generate.py を流すと、
tabledoc.yml の image が cover.png を指す。
"""

import math
import sys
from pathlib import Path

import duckdb
from PIL import Image, ImageDraw
from shapely import wkb
from shapely.geometry.base import BaseGeometry

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from municipalities import registry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NLFTP = "ducklake:https://data.queria.io/datasets/queria/nlftp/metadata.db"
WIDTH, HEIGHT = 1152, 192
# 形を収める正方形の一辺。他のデータセットの絵（絵文字）と同じくらいの大きさにする
BOX = 120
# 描いてから縮めると縁が滑らかになる
SCALE = 4
FILL = (91, 141, 239, 255)
OUTLINE = (59, 111, 208, 255)


def boundaries(codes: list[str]) -> dict[str, BaseGeometry]:
    """5 桁の団体コード → 形"""
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL spatial; LOAD spatial")
    con.execute(f"ATTACH '{NLFTP}' AS nlftp (READ_ONLY)")
    rows = con.execute(
        "SELECT city_code, ST_AsWKB(geometry) FROM nlftp.boundary.municipalities_wards_merged WHERE city_code IN (SELECT UNNEST(?))",
        [codes],
    ).fetchall()
    return {code: wkb.loads(bytes(g)) for code, g in rows}


def polygons(geom: BaseGeometry) -> list:
    return list(geom.geoms) if hasattr(geom, "geoms") else [geom]


def draw(geom: BaseGeometry) -> Image.Image:
    """経度を緯度の余弦で縮め、BOX の正方形に収めて真ん中に描く"""
    minx, miny, maxx, maxy = geom.bounds
    k = math.cos(math.radians((miny + maxy) / 2))
    w, h = (maxx - minx) * k, maxy - miny
    s = BOX * SCALE / max(w, h)
    ox = (WIDTH * SCALE - w * s) / 2
    oy = (HEIGHT * SCALE - h * s) / 2

    def xy(coords):
        return [(ox + (x - minx) * k * s, oy + (maxy - y) * s) for x, y in coords]

    img = Image.new("RGBA", (WIDTH * SCALE, HEIGHT * SCALE), (0, 0, 0, 0))
    pen = ImageDraw.Draw(img)
    for p in polygons(geom):
        pen.polygon(xy(p.exterior.coords), fill=FILL, outline=OUTLINE, width=SCALE)
        for hole in p.interiors:
            pen.polygon(xy(hole.coords), fill=(0, 0, 0, 0), outline=OUTLINE, width=SCALE)
    # 色は 2 つと縁のぼかしだけなので、16 色に減らしてファイルを小さくする
    return img.resize((WIDTH, HEIGHT), Image.LANCZOS).quantize(16)


def main(names: list[str]) -> None:
    targets = [m for m in registry.targets() if not names or m["dataset"] in names]
    shapes = boundaries([m["lg_code"][:5] for m in targets])
    missing = [m["dataset"] for m in targets if m["lg_code"][:5] not in shapes]
    for m in targets:
        shape = shapes.get(m["lg_code"][:5])
        if shape is not None:
            cover = ROOT / f"cities/{m['dataset']}/cover.png"
            cover.parent.mkdir(exist_ok=True)
            draw(shape).save(cover, optimize=True)
    print(f"{len(targets) - len(missing)} 件を描いた")
    if missing:
        print(f"形が無い: {', '.join(missing)}")


if __name__ == "__main__":
    main(sys.argv[1:])
