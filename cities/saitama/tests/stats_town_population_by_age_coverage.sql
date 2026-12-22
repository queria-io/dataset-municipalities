{# 町丁別・各歳別の人口の時点が、町丁別の世帯数と人口（town_population）の時点のどれかと同じ日であり、
   どの時点も 10 区（西区 11101 から岩槻区 11110）の町丁の行があること。時点の取り違えや、CSV の読み落としで区が減ると落ちる。 #}

with by_age as (
    select as_of_date, count(distinct city_code) as wards, min(city_code) as first_code, max(city_code) as last_code
    from {{ ref('town_population_by_age') }}
    group by as_of_date
)

select a.as_of_date, a.wards
from by_age as a
left join (select distinct as_of_date from {{ ref('town_population') }}) as t on t.as_of_date = a.as_of_date
where t.as_of_date is null
    or a.wards <> 10
    or a.first_code <> '11101'
    or a.last_code <> '11110'
