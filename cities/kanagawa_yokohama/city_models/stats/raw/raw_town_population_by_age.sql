{# 横浜市「町丁別の年齢別人口（住民基本台帳による）」の男女別・各歳別の人口（各年3月末。最新の時点は最新年の9月末）。
   pipelines/town_population.py が、1行 = 時点 × 原典の1行に、総数と年齢階級の男・女の人口を配列にして
   data/town_population/town_population_by_age.ndjson に保存する。ここで配列を縦に展開して、1行 = 時点 × 原典の1行 × 年齢階級にする
   （配列の並びは同じ長さなので、unnest は同じ位置どうしが1行になる）。
   2019年3月までは 0歳 から 99歳 と 100歳以上、2020年3月からは 0歳 から 119歳 と 120歳以上。 #}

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
        'age_male': 'INTEGER[]',
        'age_female': 'INTEGER[]'
    }
)
