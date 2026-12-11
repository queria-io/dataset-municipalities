select
    m.local_government_code,
    m.name,
    m.prefecture,
    m.level,
    r.registered_name,
    r.portal_page_url,
    r.sites,
    r.api,
    r.license,
    r.first_registered_at,
    r.updated_at,
    r.categories,
    r.dead_site_count,
    r.listed
from {{ ref('municipalities') }} as m
join {{ ref('stg_directory_reference') }} as r using (local_government_code)
