-- 工事情報の原本の一覧。原本はアセット（sha256）
select *
from {{ ref('stg_construction_source_files') }}
order by table_name, period, first_seen_at
