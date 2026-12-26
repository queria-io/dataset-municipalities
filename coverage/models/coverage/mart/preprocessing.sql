select check_id, t.local_government_code, t.item, o.observed_at, o.is_latest, kind, code, t.cause, t."rows"
from {{ ref('stg_preprocessing') }} as t
inner join {{ ref('observations') }} as o using (check_id)
order by t.local_government_code, t.item, o.observed_at, kind, code
