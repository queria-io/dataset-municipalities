{# 世帯数は、2018 年より前の時点には無く、後の時点では市の行にあること。町丁で世帯数が無いのは区切りが違う町だけなので、
   1 時点の 5% 以内であること（町の名前の形が変わって照合できなくなると落ちる）。 #}

select as_of_date
from {{ ref('stats_town_population') }}
group by as_of_date
having (as_of_date < date '2018-01-31' and count(household_total) > 0)
    or (
        as_of_date >= date '2018-01-31'
        and (
            count(household_total) filter (where row_type = '市') <> 1
            or count(*) - count(household_total) > 0.05 * count(*)
        )
    )
