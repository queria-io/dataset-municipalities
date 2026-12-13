select * from {{ ref('stg_checks_original_rows') }}
order by local_government_code, item, row_number
