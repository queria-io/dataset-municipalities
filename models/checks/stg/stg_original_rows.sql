select
    lg_code as local_government_code,
    item,
    url,
    cast(row_number as integer) as row_number,
    cells
from {{ ref('raw_original_rows') }}
