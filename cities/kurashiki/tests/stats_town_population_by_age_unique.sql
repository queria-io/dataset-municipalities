{# 町丁別の年齢別人口の行が、時点・行の順番（row_order）・年齢階級で一意であり、時点・行の区分・名前・年齢階級でも一意であること。
   行の区分は 市・地区・小地区・町丁 の 4 種類で、行の順番は 1 から欠けずに続くこと。 #}

select as_of_date, cast(row_order as varchar) as key_, age_group as age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, street_address, age_group, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_type, street_address, age_group
having count(*) > 1

union all

select as_of_date, 'row_order', null, count(distinct row_order)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date
having min(row_order) <> 1 or max(row_order) <> count(distinct row_order)

union all

select as_of_date, cast(row_order as varchar), null, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having count(distinct coalesce(street_address, '')) <> 1 or count(distinct row_type) <> 1

union all

select as_of_date, row_type, age_group, row_order
from {{ ref('stats_town_population_by_age') }}
where row_type not in ('市', '地区', '小地区', '町丁')
    or (row_type = '市') <> (street_address is null)
    or (row_type = '市') <> (row_order = 1)
