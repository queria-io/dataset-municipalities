with checked_codes as (
    select distinct local_government_code
    from {{ ref('sources') }}
),
check_items as (
    select item, ods_no as "odsNo", name, 'municipal_' || item as dataset
    from {{ ref('items') }}
),
check_coverage as (
    select c.local_government_code as lg_code, c.item, c.stage, c.stale, c.rows,
           s.url as "fileUrl", s.page_url as "pageUrl", s.title,
           cast(coalesce(s.modified, c.modified) as varchar) as modified
    from {{ ref('coverages') }} as c
    left join {{ ref('sources') }} as s using (local_government_code, item)
    join checked_codes using (local_government_code)
    where c.level = 'municipality'
),
check_issues as (
    select i.local_government_code as lg_code, i.item, i.label, i.message, coalesce(i.fixed, false) as fixed
    from {{ ref('issues') }} as i
    join {{ ref('municipalities') }} as m using (local_government_code)
    where m.level = 'municipality'
)
select cast(to_json(struct_pack(
    "schemaVersion" := 1,
    directory := (select list(d order by local_government_code) from {{ ref('directory') }} as d),
    "catalogItems" := (select list(i order by ods_no) from {{ ref('catalog_items') }} as i),
    "catalogItemDiscovery" := (
        select coalesce(list(d order by local_government_code), [])
        from {{ ref('catalog_item_discovery') }} as d
    ),
    metadata := (
        select json_merge_patch(metadata, json_object('checksGeneratedAt', cast(current_date as varchar)))
        from {{ ref('stg_directory_metadata') }}
    ),
    checks := struct_pack(
        items := (select coalesce(list(i order by "odsNo" nulls last, item), []) from check_items as i),
        coverage := (select coalesce(list(c order by lg_code, item), []) from check_coverage as c),
        issues := (select coalesce(list(i order by lg_code, item, label, message), []) from check_issues as i)
    )
)) as varchar) as snapshot
