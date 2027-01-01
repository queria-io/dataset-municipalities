{# 東京都「地震に関する地域危険度測定調査」の町丁目ごとの地域危険度。
   pipelines/seismic_risk.py が CSV の行を data/seismic_risk/seismic_risk.ndjson に保存する。
   取得元 URL は raw_seismic_risk_source を参照。 #}

select *
from read_json(
    'data/seismic_risk/seismic_risk.ndjson',
    format='newline_delimited',
    columns={
        'survey_round': 'VARCHAR',
        'shape_id': 'VARCHAR',
        'city_name': 'VARCHAR',
        'town_name': 'VARCHAR',
        'ground_class': 'VARCHAR',
        'building_collapse_risk': 'VARCHAR',
        'building_collapse_rank_order': 'VARCHAR',
        'building_collapse_rank': 'VARCHAR',
        'fire_risk': 'VARCHAR',
        'fire_rank_order': 'VARCHAR',
        'fire_rank': 'VARCHAR',
        'difficulty_coefficient': 'VARCHAR',
        'total_risk': 'VARCHAR',
        'total_rank_order': 'VARCHAR',
        'total_rank': 'VARCHAR'
    }
)
