{# 町丁別の年齢階級別人口の行が、時点・区・行の区分・町丁の名前・年齢階級で一意であること。
   区の合計と町丁の行は row_order が違うので、row_order と年齢階級でも一意であること。 #}

select as_of_date, row_order, age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, null as row_order, city_and_county || coalesce(street_address, '') || age_group as age_group, count(*) as n
from {{ ref('town_population_by_age') }}
group by as_of_date, city_and_county, row_type, street_address, age_group
having count(*) > 1
