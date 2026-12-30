{# 仙台市「町名別年齢（各歳）別住民基本台帳人口」の世帯数と人口（各年の1月1日に最も近い時点と最新の時点）。
   pipelines/town_population.py が各時点の Excel を取得し、市・区の合計の行と
   町丁目・字の行を共通キーに割り当てて data/town_population/town_population.ndjson に保存する。
   取り込んだファイルと取得元 URL は raw_town_population_source を参照。 #}

select *
from read_json(
    'data/town_population/town_population.ndjson',
    format='newline_delimited',
    columns={
        'year': 'VARCHAR',
        'as_of_date': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'row_type': 'VARCHAR',
        'street_address': 'VARCHAR',
        'household_total': 'INTEGER',
        'population_total': 'INTEGER',
        'population_male': 'INTEGER',
        'population_female': 'INTEGER',
        'source_url': 'VARCHAR'
    }
)
