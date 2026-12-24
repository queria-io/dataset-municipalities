select t.*, o.observed_at, o.is_latest
from {{ ref('raw_findings') }} as t
inner join {{ ref('stg_observations') }} as o using (check_id)
