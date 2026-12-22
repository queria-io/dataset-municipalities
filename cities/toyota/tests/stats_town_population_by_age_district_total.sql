{# 町丁字別の年齢別人口の総数の和が、時点ごとに全市の行と、時点・地区ごとに町丁字別世帯数・人口の地区の行と一致すること（人口・男・女のそれぞれ。差は 0）。
   年齢別人口には全市・地区・町の合計の行が無いので、町丁字の行の和で比べる。町丁字の読み落としで和がずれると落ちる。
   年齢別人口の町丁字の地区は、人口の表の同じ時点・行の区分・名前の行がある地区。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

age as (
    select
        a.as_of_date,
        o.district,
        sum(a.population_total) as population_total,
        sum(a.population_male) as population_male,
        sum(a.population_female) as population_female
    from {{ ref('stats_town_population_by_age') }} as a
    left join ordered as o
        on o.as_of_date = a.as_of_date
        and o.row_type = a.row_type
        and o.street_address = a.street_address
    where a.age_group = '総数'
    group by a.as_of_date, o.district
),

reference as (
    select as_of_date, street_address as district, population_total, population_male, population_female
    from ordered
    where row_type = '地区'
)

select
    coalesce(a.as_of_date, r.as_of_date) as as_of_date,
    coalesce(a.district, r.district) as district,
    a.population_total as by_age_total,
    r.population_total as reference_total
from age as a
full outer join reference as r
    on r.as_of_date = a.as_of_date
    and r.district = a.district
where a.district is null
    or r.district is null
    or a.population_total <> r.population_total
    or a.population_male <> r.population_male
    or a.population_female <> r.population_female

union all

select
    a.as_of_date,
    null as district,
    sum(a.population_total) as by_age_total,
    max(c.population_total) as reference_total
from {{ ref('stats_town_population_by_age') }} as a
inner join {{ ref('stats_town_population') }} as c
    on c.as_of_date = a.as_of_date and c.row_type = '市'
where a.age_group = '総数'
group by a.as_of_date
having sum(a.population_total) <> max(c.population_total)
    or sum(a.population_male) <> max(c.population_male)
    or sum(a.population_female) <> max(c.population_female)
