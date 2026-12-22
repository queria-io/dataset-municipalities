{# 広島市「年齢別人口（町丁目別）」（住民基本台帳。2003 年 3 月末から）。
   pipelines/town_population.py が各時点の Excel または CSV を取得し、町丁目ごとの 1 歳ごとの人口の行を
   共通キーに割り当てて data/town_population/town_population_by_age.ndjson に保存する。
   取り込んだ時点と取得元 URL は raw_town_population_source を参照。 #}

select *
from read_json(
    'data/town_population/town_population_by_age.ndjson',
    format='newline_delimited',
    columns={
        'year': 'VARCHAR',
        'as_of_date': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'row_type': 'VARCHAR',
        'street_address': 'VARCHAR',
        'age_group': 'VARCHAR',
        'age_from': 'VARCHAR',
        'age_to': 'VARCHAR',
        'population_total': 'VARCHAR',
        'population_male': 'VARCHAR',
        'population_female': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
