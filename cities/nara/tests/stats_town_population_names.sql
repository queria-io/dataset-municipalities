{# 10 人以上の町丁が、次の時点にも同じ地区に同じ名前で載ること（名前の読み違いや行の欠落で落ちる）。
   地区の名前は「地区」で終わり、町丁の名前は終わらないこと。 #}

with grouped as (
    select
        *,
        max(case when row_type = '地区' then street_address end) over (
            partition by as_of_date, district_order
        ) as district
    from (
        select
            *,
            max(case when row_type = '地区' then row_order end) over (partition by as_of_date order by row_order) as district_order
        from {{ ref('stats_town_population') }}
    )
),

dates as (
    select as_of_date, lead(as_of_date) over (order by as_of_date) as next_date
    from (select distinct as_of_date from grouped)
)

select d.next_date as as_of_date, t.district, t.street_address
from grouped as t
join dates as d using (as_of_date)
left join grouped as n
    on n.as_of_date = d.next_date and n.row_type = '町丁' and n.district = t.district and n.street_address = t.street_address
where t.row_type = '町丁' and t.population_total >= 10 and d.next_date is not null and n.as_of_date is null

union all

select as_of_date, null, street_address
from grouped
where row_type not in ('地区', '町丁') or street_address is null
    or (row_type = '地区') <> ends_with(street_address, '地区')
