select m.*, c.checked_on
from {{ ref('stg_municipality') }} as m
left join {{ ref('stg_checks_checked_on') }} as c using (local_government_code)
