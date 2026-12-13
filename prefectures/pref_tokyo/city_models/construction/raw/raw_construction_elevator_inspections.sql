{# 都営地下鉄各駅エレベーター点検・工事日程データ（東京都交通局）。期間ごとに一番新しい原本の行。
   pipelines/construction.py が data/construction/elevator_inspections.ndjson に保存する。 #}

select *
from read_json(
    'data/construction/elevator_inspections.ndjson',
    format='newline_delimited',
    columns={
        'line_number': 'VARCHAR',
        'railway_id': 'VARCHAR',
        'railway_code': 'VARCHAR',
        'railway_name': 'VARCHAR',
        'railway_name_en': 'VARCHAR',
        'station_id': 'VARCHAR',
        'station_code': 'VARCHAR',
        'station_order': 'VARCHAR',
        'station_name': 'VARCHAR',
        'station_name_en': 'VARCHAR',
        'elevator_id': 'VARCHAR',
        'floors': 'VARCHAR',
        'location': 'VARCHAR',
        'latitude': 'VARCHAR',
        'longitude': 'VARCHAR',
        'weight_limit': 'VARCHAR',
        'time_of_day': 'VARCHAR',
        'inspection_date': 'VARCHAR',
        'start_time': 'VARCHAR',
        'end_time': 'VARCHAR',
        'barrier_free_route': 'VARCHAR',
        'period': 'VARCHAR',
        'source_url': 'VARCHAR',
        'source_sha256': 'VARCHAR'
    }
)
