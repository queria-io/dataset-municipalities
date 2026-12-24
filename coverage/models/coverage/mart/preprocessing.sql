select check_id, local_government_code, item, observed_at, is_latest, kind, code, cause, "rows"
from {{ ref('stg_preprocessing') }}
order by local_government_code, item, observed_at, kind, code
