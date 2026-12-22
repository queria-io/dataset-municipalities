{# 町丁別の世帯数と人口で、前の時点にあって次の時点で無くなった町丁は、前の時点で世帯数も人口も 0 であること。
   原典が人口と世帯数が 0 の町丁を載せなくなった（2024 年 7 月から）以外の理由で町丁の行が消えると、
   区の人口が減るので落ちる。町丁の行を 1 つ読み落とすと落ちる（最初の時点と、前の時点で人口が 0 の町丁は除く）。 #}

with points as (
    select distinct as_of_date from {{ ref('town_population') }}
),

pairs as (
    select as_of_date, lag(as_of_date) over (order by as_of_date) as previous_date from points
)

select p.previous_date, p.as_of_date, t.city_and_county, t.street_address, t.household_total, t.population_total
from pairs as p
inner join {{ ref('town_population') }} as t on t.as_of_date = p.previous_date
left join {{ ref('town_population') }} as n
    on n.as_of_date = p.as_of_date and n.city_code = t.city_code and n.street_address = t.street_address
where n.as_of_date is null
    and (t.household_total <> 0 or t.population_total <> 0)
