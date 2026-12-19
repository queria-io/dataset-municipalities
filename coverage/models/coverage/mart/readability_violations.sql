select * from {{ ref('stg_checks_readability_violation') }}
order by local_government_code, item, rule_id
