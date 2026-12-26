with checked_codes as (
    select distinct local_government_code
    from {{ ref('sources') }}
),
check_coverage as (
    select c.local_government_code as lg_code, c.item, c.stage, c.status, c.marks, c.stale, c.rows,
           s.url as "fileUrl", s.page_url as "pageUrl", s.title,
           cast(coalesce(s.modified, c.modified) as varchar) as modified
    from {{ ref('coverages') }} as c
    left join {{ ref('sources') }} as s using (local_government_code, item)
    join checked_codes using (local_government_code)
    where c.level = 'municipality' and c.checked
),
check_items as (
    select item, ods_no as "odsNo", name, 'municipal_' || item as dataset
    from {{ ref('items') }}
    where item in (select item from check_coverage)
),
check_issues as (
    select i.local_government_code as lg_code, i.item, i.label, i.message, coalesce(i.fixed, false) as fixed, i.fix
    from {{ ref('issues') }} as i
    join {{ ref('municipalities') }} as m using (local_government_code)
    where m.level = 'municipality'
),
{# 市区町村×項目のすべての組の状況。まだ探していない組も unchecked として載せる #}
status_items as (
    select item, ods_no as "odsNo", name, 'municipal_' || item as dataset
    from {{ ref('items') }}
),
status_municipalities as (
    select local_government_code as lg_code, map_from_entries(list((item, status) order by item)) as items,
           map_from_entries(list((item, conformance) order by item) filter (where conformance is not null)) as conformance,
           any_value(m.checked_on) as "checkedOn"
    from {{ ref('coverages') }} as c
    join {{ ref('municipalities') }} as m using (local_government_code)
    where c.level = 'municipality'
    group by local_government_code
)
select cast(to_json(struct_pack(
    "schemaVersion" := 1,
    directory := (select list(d order by local_government_code) from {{ ref('directory') }} as d),
    "catalogItems" := (select list(i order by ods_no) from {{ ref('catalog_items') }} as i),
    "catalogItemDiscovery" := (
        select coalesce(list(d order by local_government_code), [])
        from {{ ref('catalog_item_discovery') }} as d
    ),
    metadata := (select metadata from {{ ref('stg_directory_metadata') }}),
    checks := struct_pack(
        items := (select coalesce(list(i order by "odsNo" nulls last, item), []) from check_items as i),
        coverage := (select coalesce(list(c order by lg_code, item), []) from check_coverage as c),
        issues := (select coalesce(list(i order by lg_code, item, label, message), []) from check_issues as i)
    ),
    status := struct_pack(
        definitions := (
            select list(struct_pack(status := s.status, axis := s.axis, text := s.text, description := s.description) order by s.position)
            from {{ ref('statuses') }} as s
        ),
        items := (select list(i order by "odsNo" nulls last, item) from status_items as i),
        municipalities := (select coalesce(list(m order by lg_code), []) from status_municipalities as m)
    )
)) as varchar) as snapshot
