{# 大津市の町丁別と学区別の世帯数と男女別人口。
   pipelines/town_population.py が大津市オープンデータの各時点の CSV から市・学区の合計と町丁の行を読み、共通キーに割り当てて
   data/town_population/town_population.ndjson に保存する。
   取り込んだ時点と取得元 URL は raw_stats_town_population_source を参照。 #}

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
