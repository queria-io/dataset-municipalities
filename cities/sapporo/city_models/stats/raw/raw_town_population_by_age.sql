{# 札幌市「町名、条丁目別年齢（5歳階級）別人口（住民基本台帳人口）」（1998年から毎年10月1日現在）。
   pipelines/town_population_by_age.py が各時点の CSV を取得し、市の合計・区の合計・町丁目の行を
   共通キーに割り当てて data/town_population_by_age/town_population_by_age.ndjson に保存する（年齢階級は横持ち）。
   取り込んだ時点と取得元 URL は raw_town_population_by_age_source を参照。 #}

select *
from read_json(
    'data/town_population_by_age/town_population_by_age.ndjson',
    format='newline_delimited',
    columns={
        'as_of_date': 'VARCHAR',
        'row_order': 'INTEGER',
        'city_code': 'VARCHAR',
        'city_and_county': 'VARCHAR',
        'area_level': 'VARCHAR',
        'street_address': 'VARCHAR',
        'population_total': 'VARCHAR',
        'age_0_4': 'VARCHAR',
        'age_5_9': 'VARCHAR',
        'age_10_14': 'VARCHAR',
        'age_15_19': 'VARCHAR',
        'age_20_24': 'VARCHAR',
        'age_25_29': 'VARCHAR',
        'age_30_34': 'VARCHAR',
        'age_35_39': 'VARCHAR',
        'age_40_44': 'VARCHAR',
        'age_45_49': 'VARCHAR',
        'age_50_54': 'VARCHAR',
        'age_55_59': 'VARCHAR',
        'age_60_64': 'VARCHAR',
        'age_65_69': 'VARCHAR',
        'age_70_74': 'VARCHAR',
        'age_75_79': 'VARCHAR',
        'age_80_84': 'VARCHAR',
        'age_85_89': 'VARCHAR',
        'age_90_94': 'VARCHAR',
        'age_95_99': 'VARCHAR',
        'age_100_plus': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
