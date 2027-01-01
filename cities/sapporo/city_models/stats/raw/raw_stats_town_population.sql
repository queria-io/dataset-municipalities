{# 札幌市「町名・条丁目別世帯数及び男女別人口（住民基本台帳人口）」（1998年10月以降の公開されている全時点）。
   pipelines/town_population.py が各時点の CSV を取得し、市の合計・区の合計・区の小計・町の小計・町丁目の行を
   共通キーに割り当てて data/town_population/town_population.ndjson に保存する。
   取り込んだ時点と取得元 URL は raw_town_population_source を参照。 #}

select *
from read_json(
    'data/town_population/town_population.ndjson',
    format='newline_delimited',
    columns={
        'as_of_date': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'area_level': 'VARCHAR',
        'street_address': 'VARCHAR',
        'household_total': 'VARCHAR',
        'population_total': 'VARCHAR',
        'population_male': 'VARCHAR',
        'population_female': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
