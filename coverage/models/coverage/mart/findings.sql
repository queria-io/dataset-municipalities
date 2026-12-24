select check_id, local_government_code, item, observed_at, is_latest, kind, code, cause, "count", corrected
from {{ ref('stg_findings') }}
order by local_government_code, item, observed_at, kind, code
