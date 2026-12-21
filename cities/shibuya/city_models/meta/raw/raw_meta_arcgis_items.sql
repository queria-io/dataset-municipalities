{# SHIBUYA OPEN DATA の組織の全アイテム。pipelines/arcgis.py が取得のたびに書く #}

select *
from read_json(
    'data/arcgis/items.ndjson',
    format='newline_delimited',
    columns={
        'item_id': 'VARCHAR',
        'title': 'VARCHAR',
        'item_type': 'VARCHAR',
        'service_url': 'VARCHAR',
        'item_url': 'VARCHAR',
        'schema_name': 'VARCHAR',
        'table_name': 'VARCHAR',
        'view_of': 'VARCHAR',
        'skip_reason': 'VARCHAR',
        'modified_at': 'TIMESTAMPTZ',
        'retrieved_at': 'TIMESTAMPTZ'
    }
)
