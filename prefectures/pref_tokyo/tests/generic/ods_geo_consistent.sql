{# 地図表示用の列が壊れていないことを確かめる。geometry 列を持つ mart モデルに付ける。

   見るもの:
   - 座標が日本の値域に入っている
   - geo_latitude / geo_longitude / geo_source / geo_level / geometry の有無が揃っている
   - geo_source / geo_level の値が語彙どおりで、両者の組み合わせが整合している
     （原典由来なら geo_level は source、ABR 由来なら ABR の粒度）
   - geo_source のラベルが実際に採用した値と合っている（source なら原典のまま、
     source_swapped なら緯度と経度が入れ替わっている、abr なら原典の座標が使えない）
   - 市区町村代表点を採用していない
   - ST_Point の引数順を取り違えていない（経度が X、緯度が Y） #}

{% test ods_geo_consistent(model) %}

select
    latitude,
    longitude,
    geo_latitude,
    geo_longitude,
    geo_source,
    geo_level,
    geometry
from {{ model }}
where
    (geo_latitude is not null and geo_latitude not between 20.0 and 46.0)
    or (geo_longitude is not null and geo_longitude not between 122.0 and 154.5)
    or (geo_latitude is null) <> (geo_longitude is null)
    or (geo_source is null) <> (geo_latitude is null)
    or (geo_level is null) <> (geo_latitude is null)
    or (geometry is null) <> (geo_latitude is null)
    or geo_source not in ('source', 'source_swapped', 'abr')
    or geo_level not in (
        'source', 'residential_detail', 'residential_block',
        'machiaza_detail', 'machiaza'
    )
    or (geo_source in ('source', 'source_swapped')) <> (geo_level = 'source')
    or (geo_source = 'source'
        and (geo_latitude is distinct from latitude or geo_longitude is distinct from longitude))
    or (geo_source = 'source_swapped'
        and (geo_latitude is distinct from longitude or geo_longitude is distinct from latitude))
    or (
        -- ABR で補うのは原典の座標が使えない行だけ。原典が使えるのに abr が
        -- 立っていたら、優先順位が壊れている
        geo_source = 'abr'
        and (
            {{ ods_geo_in_range('try_cast(latitude as double)', 'try_cast(longitude as double)') }}
            or {{ ods_geo_in_range('try_cast(longitude as double)', 'try_cast(latitude as double)') }}
        )
    )
    or (
        geometry is not null
        and (
            st_x(geometry) not between 122.0 and 154.5
            or st_y(geometry) not between 20.0 and 46.0
        )
    )

{% endtest %}
