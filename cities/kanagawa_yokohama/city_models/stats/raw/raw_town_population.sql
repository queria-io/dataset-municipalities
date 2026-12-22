{# 横浜市「町丁別人口（住民基本台帳による）」の世帯数と人口（各年12月末。最新年に12月末が無いときは最新の月末）。
   pipelines/town_population.py が各時点の Excel を取得し、市・区の合計の行と町丁目・丁目の行を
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
        'household_total': 'INTEGER',
        'population_total': 'INTEGER',
        'population_male': 'INTEGER',
        'population_female': 'INTEGER',
        'source_url': 'VARCHAR'
    }
)
