{# 町丁目の境界（地域危険度の SHP）。pipelines/seismic_risk.py が data/seismic_risk/shapefile.* に保存する。
   属性表の文字列は Shift_JIS で DuckDB が読めないので、番号の ID だけ選ぶ。
   ID は CSV の行の順（shape_id）で、並びが同じことはパイプラインが DBF の区市町名・町丁目名で確かめている。
   座標系は JGD2000 平面直角座標系第 9 系（EPSG:2451）。 #}

select
    cast(id as varchar) as shape_id,
    geom
from st_read('data/seismic_risk/shapefile.shp', open_options=['ENCODING=ISO-8859-1'])
