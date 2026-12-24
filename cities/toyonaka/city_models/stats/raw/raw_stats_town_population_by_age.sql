{# 町丁目別の年齢別人口。pipelines/town_population.py が取り込む時点の市と町丁目の行を
   data/town_population/town_population_by_age.ndjson に保存する。取得元は raw_stats_town_population_source を参照。 #}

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
