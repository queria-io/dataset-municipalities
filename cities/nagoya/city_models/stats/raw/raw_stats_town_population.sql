{# 名古屋市「学区別、町丁目(字)別、世帯数、公簿人口(区別)」（各年1月1日現在、2006年以降）。
   pipelines/town_population.py が各年の Excel を取得し、区の合計・学区の合計・町丁目の行を
   共通キーに割り当てて data/town_population/town_population.ndjson に保存する（区・学区・町丁目と、町丁目の下の丁目・字の行。番の行は含まない）。
   取り込んだ年と取得元 URL は raw_stats_town_population_source を参照。 #}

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
        'school_district': 'VARCHAR',
        'street_address': 'VARCHAR',
        'household_total': 'VARCHAR',
        'population_total': 'VARCHAR',
        'population_male': 'VARCHAR',
        'population_female': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
