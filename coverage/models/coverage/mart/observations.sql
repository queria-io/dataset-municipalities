{# 記録には URL の SHA-256 だけがあるので、いま判定に使っているファイルの URL を照合して補う #}
with urls as (
    select distinct sha256(url) as url_sha256, url
    from {{ ref('stg_checks_source') }}
    where url is not null
)
select
    check_id, local_government_code, item, observed_at,
    row_number() over (
        partition by local_government_code, item
        order by observed_at desc, run_id desc, attempt desc
    ) = 1 as is_latest,
    discovery, download, shaping, quality, reason, cause, failed_requests,
    url, url_sha256, "rows",
    license, license_source, license_link,
    ids_compared, ids_changed, ids_format_only, ids_renumbered, ids_unresolved,
    elapsed_ms, run_id, attempt, revision
from {{ ref('stg_observations') }}
left join urls using (url_sha256)
order by local_government_code, item, observed_at
