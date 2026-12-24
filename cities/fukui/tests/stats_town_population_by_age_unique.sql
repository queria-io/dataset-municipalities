{# 町丁別の年齢別人口の行が、時点・行の順番・年齢階級で一意で、時点・町丁の名前・年齢階級でも一意であること。
   町丁の行の順番が欠けなく並ぶこと（市の行と地区 48 行の後の 50 から）。町丁の読み落としで落ちる。 #}

select as_of_date, cast(row_order as varchar) as key, age_group, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, street_address, age_group, count(*)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address, age_group
having count(*) > 1

union all

select as_of_date, 'row_order', null, count(distinct row_order)
from {{ ref('stats_town_population_by_age') }}
group by as_of_date
having min(row_order) <> 50 or max(row_order) - min(row_order) + 1 <> count(distinct row_order)
