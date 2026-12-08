select *
from read_csv(
    'data/residential/frontage_point.csv',
    header = true,
    columns = {
        'town_code': 'INTEGER',
        'source_block_number': 'INTEGER',
        'easting': 'DOUBLE',
        'northing': 'DOUBLE'
    }
)
