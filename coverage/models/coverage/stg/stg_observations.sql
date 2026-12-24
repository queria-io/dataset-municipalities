{# 記録には URL の SHA-256 だけがあるので、いま判定に使っているファイルの URL を照合して補う #}
with urls as (
    select distinct sha256(url) as url_sha256, url
    from {{ ref('stg_checks_source') }}
    where url is not null
)
select
    o.*,
    u.url,
    row_number() over (
        partition by o.local_government_code, o.item
        order by o.observed_at desc, o.run_id desc, o.attempt desc
    ) = 1 as is_latest
from {{ ref('raw_observations') }} as o
left join urls as u using (url_sha256)
