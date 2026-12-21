-- 避難場所エリア。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
    "FID" as feature_id,
    "避難場所番" as evacuation_site_number,
    "避難場所名" as evacuation_site_name,
    st_geomfromgeojson("_geometry") as geometry,
    _arcgis_item as arcgis_item_id
from {{ ref('raw_disaster_prevention_evacuation_areas') }}
