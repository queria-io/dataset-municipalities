{# 町丁別の年齢別人口の総数の和が、時点・区ごとに、町丁別世帯数・人口の区の合計の行と一致すること（人口・男・女のそれぞれ。差は 0）。
   年齢別人口には区の合計の行が無いので、町丁・丁目の行の和で比べる。町丁の読み落としで和がずれると落ちる。 #}

with age as (
    select
        as_of_date,
        city_code,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date, city_code
),

ward as (
    select as_of_date, city_code, population_total, population_male, population_female
    from {{ ref('stats_town_population') }}
    where row_type = '区'
)

select
    coalesce(a.as_of_date, w.as_of_date) as as_of_date,
    coalesce(a.city_code, w.city_code) as city_code,
    a.population_total as by_age_total,
    w.population_total as ward_total,
    a.population_male as by_age_male,
    w.population_male as ward_male,
    a.population_female as by_age_female,
    w.population_female as ward_female
from age as a
full outer join ward as w
    on w.as_of_date = a.as_of_date
    and w.city_code = a.city_code
where a.city_code is null
    or w.city_code is null
    or a.population_total <> w.population_total
    or a.population_male <> w.population_male
    or a.population_female <> w.population_female
