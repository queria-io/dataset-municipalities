select * from {{ ref('stg_readability_rule_definition') }}
order by rule_id
