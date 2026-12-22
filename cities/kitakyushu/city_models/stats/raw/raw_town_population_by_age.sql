{# 北九州市「各月町・世帯・男女・年齢別」の年齢 5 歳階級別人口（住民基本台帳。1989 年 9 月末から）。
   pipelines/town_population.py が区ごとの各時点の Excel を取得し、区の合計・町丁ごとの総数・5 歳階級・年齢不詳の行を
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
        'source_url': 'VARCHAR'
    }
)
