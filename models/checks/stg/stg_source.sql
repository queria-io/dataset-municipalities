select
    lg_code as local_government_code,
    item,
    title,
    file_name,
    url,
    page_url,
    format,
    license,
    cast(modified as date) as modified
from {{ ref('raw_source') }}
