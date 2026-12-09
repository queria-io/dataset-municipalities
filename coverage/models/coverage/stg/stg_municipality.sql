select * rename (lg_code as local_government_code) from {{ ref('raw_municipality') }}
