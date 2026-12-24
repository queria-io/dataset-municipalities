select t.*, o.observed_at, o.is_latest
from {{ ref('raw_preprocessing') }} as t
inner join {{ ref('stg_observations') }} as o using (check_id)
