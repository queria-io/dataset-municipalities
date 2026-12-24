{# 地区の行が、その後に続く町丁の行の和と一致すること（世帯数・人口・男・女）。町丁の行はどれも地区の行の後にあること。 #}

with grouped as (
    select
        *,
        max(case when row_type = '地区' then row_order end) over (partition by as_of_date order by row_order) as district_order
    from {{ ref('stats_town_population') }}
)

select as_of_date, district_order
from grouped
group by as_of_date, district_order
having district_order is null
    or count(*) filter (where row_type = '町丁') = 0
    or sum(household_total) filter (where row_type = '町丁') is distinct from max(household_total) filter (where row_type = '地区')
    or sum(population_total) filter (where row_type = '町丁') is distinct from max(population_total) filter (where row_type = '地区')
    or sum(population_male) filter (where row_type = '町丁') is distinct from max(population_male) filter (where row_type = '地区')
    or sum(population_female) filter (where row_type = '町丁') is distinct from max(population_female) filter (where row_type = '地区')
