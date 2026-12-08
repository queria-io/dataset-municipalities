select *
from read_csv(
    'data/residential/street_block.csv',
    header = true,
    columns = {
        'town_code': 'INTEGER',
        'town_name': 'VARCHAR',
        'block_number': 'INTEGER',
        'easting': 'DOUBLE',
        'northing': 'DOUBLE'
    }
)
