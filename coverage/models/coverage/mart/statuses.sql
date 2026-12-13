select * from {{ ref('stg_status_definition') }}
order by position
