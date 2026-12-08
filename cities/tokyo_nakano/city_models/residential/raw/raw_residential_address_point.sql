select *
from read_csv(
    'data/residential/address_point.csv',
    header = true,
    columns = {
        'town_code': 'INTEGER',
        'source_block_number': 'INTEGER',
        'residence_number': 'INTEGER',
        'residence_suffix': 'INTEGER',
        'easting': 'DOUBLE',
        'northing': 'DOUBLE',
        'longitude': 'DOUBLE',
        'latitude': 'DOUBLE'
    }
)
