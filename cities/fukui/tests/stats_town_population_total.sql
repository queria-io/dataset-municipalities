{# 町丁の行の和と、地区の行の和が、それぞれ市の行と一致すること（世帯数・人口・男・女。差は 0）。
   町丁がどの地区かは原典に無いので、地区ごとの町丁の和は確かめない。町丁や地区の読み落としや読み違いで落ちる。 #}

with sums as (
    select
        as_of_date,
        row_type,
        count(*) as rows_,
        sum(household_total) as household_total,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('stats_town_population') }}
    group by as_of_date, row_type
),

parts as (
    select d.as_of_date, t.row_type
    from (select distinct as_of_date from sums) as d
    cross join (values ('地区'), ('町丁')) as t(row_type)
)

select p.as_of_date, p.row_type, c.population_total as city_population, s.population_total as sum_population
from parts as p
left join sums as c on c.as_of_date = p.as_of_date and c.row_type = '市'
left join sums as s on s.as_of_date = p.as_of_date and s.row_type = p.row_type
where c.rows_ is distinct from 1
    or c.household_total is distinct from s.household_total
    or c.population_total is distinct from s.population_total
    or c.population_male is distinct from s.population_male
    or c.population_female is distinct from s.population_female
