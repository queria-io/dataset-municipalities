{# 時点 × 地区、時点 × 地区 × 町丁が一意で、行番号が 1 から欠けずに並ぶこと。同じ名前の町丁は別の地区にだけある。 #}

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
)

select as_of_date, row_type, district, street_address
from grouped
group by as_of_date, row_type, district, street_address
having count(*) > 1

union all

select as_of_date, null, null, null
from grouped
group by as_of_date
having count(distinct row_order) <> count(*) or min(row_order) <> 1 or max(row_order) <> count(*)
