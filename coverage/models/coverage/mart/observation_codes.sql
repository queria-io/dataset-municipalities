select kind, code, cause, text, text_en from {{ ref('stg_observation_code') }}
order by kind, code
