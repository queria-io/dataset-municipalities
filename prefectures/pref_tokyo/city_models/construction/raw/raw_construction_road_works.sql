{# 23区内 都道の路上工事情報（東京都建設局）。期間ごとに一番新しい原本の行。
   pipelines/construction.py が data/construction/road_works.ndjson に保存する。 #}

select *
from read_json(
    'data/construction/road_works.ndjson',
    format='newline_delimited',
    columns={
        'line_number': 'VARCHAR',
        'road_name': 'VARCHAR',
        'operator_name': 'VARCHAR',
        'direction': 'VARCHAR',
        'start_address': 'VARCHAR',
        'end_address': 'VARCHAR',
        'lane_restriction': 'VARCHAR',
        'work_type': 'VARCHAR',
        'purpose': 'VARCHAR',
        'start_year': 'VARCHAR',
        'start_month': 'VARCHAR',
        'end_year': 'VARCHAR',
        'end_month': 'VARCHAR',
        'start_time_1': 'VARCHAR',
        'end_time_1': 'VARCHAR',
        'start_time_2': 'VARCHAR',
        'end_time_2': 'VARCHAR',
        'period': 'VARCHAR',
        'source_url': 'VARCHAR',
        'source_sha256': 'VARCHAR'
    }
)
