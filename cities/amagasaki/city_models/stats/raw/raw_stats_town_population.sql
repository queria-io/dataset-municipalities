{# 尼崎市「尼崎市の人口（町丁・年齢別世帯数及び人口［3月末データ］）」（住民基本台帳。2013 年 3 月末から）。
   pipelines/town_population.py が各時点の Excel を取得し、全市の合計・地区の合計・町丁の行を共通キーに割り当てて
   data/town_population/town_population.ndjson に保存する。
   取り込んだ時点と取得元 URL は raw_town_population_source を参照。 #}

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
        'household_total': 'VARCHAR',
        'population_total': 'VARCHAR',
        'population_male': 'VARCHAR',
        'population_female': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
