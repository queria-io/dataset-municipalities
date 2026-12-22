{# 仙台市の年齢階級別人口。pipelines/town_population.py が、1行 = 時点 × 原典の1行に、総数と年齢階級の人口を配列にして
   data/town_population/town_population_by_age.ndjson に保存する。ここで配列を縦に展開して、1行 = 時点 × 原典の1行 × 年齢階級にする
   （配列の並びは同じ長さなので、unnest は同じ位置どうしが1行になる）。
   2007年まで0〜19歳は1歳階級・20歳以降は5歳階級（100歳以上まで）、2008年以降は1歳階級（100歳以上まで）。 #}

select
    as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    unnest(age_group) as age_group,
    unnest(age_from) as age_from,
    unnest(age_to) as age_to,
    unnest(age_total) as population_total,
    unnest(age_male) as population_male,
    unnest(age_female) as population_female,
    source_url
from read_json(
    'data/town_population/town_population_by_age.ndjson',
    format='newline_delimited',
    columns={
        'as_of_date': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'row_type': 'VARCHAR',
        'street_address': 'VARCHAR',
        'source_url': 'VARCHAR',
        'age_group': 'VARCHAR[]',
        'age_from': 'INTEGER[]',
        'age_to': 'INTEGER[]',
        'age_total': 'INTEGER[]',
        'age_male': 'INTEGER[]',
        'age_female': 'INTEGER[]'
    }
)
