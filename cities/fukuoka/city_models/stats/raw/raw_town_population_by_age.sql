{# 福岡市オープンデータ「登録人口（日本人・公称町別・男女別・5歳階級別）」（9月末、2004年から）。
   pipelines/town_population.py が各年の CSV を取得し、公称町ごとの5歳階級の男女別人口を
   1階級1行に組み替えて data/town_population/town_population_by_age.ndjson に保存する。 #}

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
