{# 工事情報の原本の一覧（1行 = 1ファイル × sha256）。前のバージョンの一覧を引き継いで足していく。
   pipelines/construction.py が data/construction/source_files.ndjson に保存する。 #}

select *
from read_json(
    'data/construction/source_files.ndjson',
    format='newline_delimited',
    columns={
        'table_name': 'VARCHAR',
        'package_id': 'VARCHAR',
        'resource_name': 'VARCHAR',
        'source_url': 'VARCHAR',
        'page_url': 'VARCHAR',
        'period': 'VARCHAR',
        'sha256': 'VARCHAR',
        'bytes': 'VARCHAR',
        'first_seen_at': 'VARCHAR',
        'last_seen_at': 'VARCHAR'
    }
)
