{# さいたま市「町丁字別年齢別人口」（住民基本台帳。各年1月1日現在）。
   pipelines/town_population.py が埼玉県オープンデータポータルの CSV を取得し、
   町丁ごとの各歳の行を data/town_population/town_population_by_age.ndjson に保存する。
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
