{# 町丁の行数が、前の時点より 10 以上減らないこと。町丁の読み落としで落ちる（和の検査で分からない、人口の少ない町丁の分）。 #}

with counts as (
    select as_of_date, count(*) filter (where row_type = '町丁') as towns
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select as_of_date, towns, previous_towns
from (select *, lag(towns) over (order by as_of_date) as previous_towns from counts)
where towns = 0 or towns <= previous_towns - 10
