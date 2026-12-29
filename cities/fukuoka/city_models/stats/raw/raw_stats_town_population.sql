{# 福岡市オープンデータ「住民基本台帳 日本人登録人口（公称町別）男女別人口及び世帯数（年一括ファイル）」（毎月末、2001年4月から2023年12月）と、
   「登録人口（日本人・公称町別・男女別・5歳階級別）」（9月末）のうち、上の Excel に無い時点。
   pipelines/town_population.py が Excel と CSV を取得し、区の合計の行と公称町（町丁字）の行を
   共通キーに割り当てて data/town_population/town_population.ndjson に保存する。
   取り込んだファイルと取得元 URL は raw_town_population_source を参照。 #}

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
