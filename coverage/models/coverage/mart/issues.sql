{# 直し方の文言は列名だけを差し込む #}
select
    i.*,
    replace(l.fix, '{column}', coalesce(i.column_name, '')) as fix
from {{ ref('stg_checks_issue') }} as i
left join {{ ref('stg_label') }} as l using (label)
