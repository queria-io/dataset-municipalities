{# 豊田市「町丁字別人口・世帯数」（住民基本台帳）。
   pipelines/town_population.py が各時点の Excel から全市・地区・町の合計と丁目・字の行を読み、共通キーに割り当てて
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
