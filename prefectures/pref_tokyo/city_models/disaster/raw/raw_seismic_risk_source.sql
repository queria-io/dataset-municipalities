{# 地域危険度の取得元（1行 = 1ファイル）。
   pipelines/seismic_risk.py が data/seismic_risk/source.ndjson に保存する。 #}

select *
from read_json(
    'data/seismic_risk/source.ndjson',
    format='newline_delimited',
    columns={
        'kind': 'VARCHAR',
        'url': 'VARCHAR',
        'fetched_at': 'VARCHAR',
        'row_count': 'VARCHAR'
    }
)
