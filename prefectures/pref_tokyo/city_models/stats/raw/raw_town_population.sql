{# 東京都「住民基本台帳による東京都の世帯と人口（町丁別・年齢別）」第5表（区市町村、町丁別の世帯数及び男女別人口）。
   pipelines/town_population.py が 1995年分以降の各年の全都の CSV を取得し、列を共通キーに割り当てて
   data/town_population/town_population.ndjson に保存する。
   取り込んだ年と取得元 URL は raw_town_population_source を参照。 #}

select *
from read_json(
    'data/town_population/town_population.ndjson',
    format='newline_delimited',
    columns={
        'year': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'area_level': 'VARCHAR',
        'street_address': 'VARCHAR',
        'household_total': 'VARCHAR',
        'population_total': 'VARCHAR',
        'population_male': 'VARCHAR',
        'population_female': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
