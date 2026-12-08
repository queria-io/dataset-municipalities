select *
from read_csv(
    'data/residential/source_file.csv',
    header = true,
    columns = {
        'layer_id': 'INTEGER',
        'layer_name': 'VARCHAR',
        'url': 'VARCHAR',
        'sha256': 'VARCHAR',
        'bytes': 'BIGINT',
        'last_modified': 'VARCHAR',
        'etag': 'VARCHAR',
        'catalog_date': 'DATE'
    }
)
