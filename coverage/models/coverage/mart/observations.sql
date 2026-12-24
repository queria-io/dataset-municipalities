select
    check_id, local_government_code, item, observed_at, is_latest,
    discovery, download, shaping, quality, reason, cause, failed_requests,
    url, url_sha256, "rows",
    license, license_source, license_link,
    ids_compared, ids_changed, ids_format_only, ids_renumbered, ids_unresolved,
    elapsed_ms, run_id, attempt, revision
from {{ ref('stg_observations') }}
order by local_government_code, item, observed_at
