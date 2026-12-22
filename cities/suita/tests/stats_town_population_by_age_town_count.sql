{# 町丁別の年齢別人口で、町丁の行数が、前の時点より減らないこと。
   原典は人口が 0 の町丁の行も持つので、行数は町丁の新設でしか変わらない。 #}

with counts as (
    select as_of_date, count(distinct row_order) as towns
    from {{ ref('stats_town_population_by_age') }}
    where row_type = '町丁'
    group by as_of_date
),

with_previous as (
    select
        *,
        lag(towns) over (order by as_of_date) as previous_towns
    from counts
)

select as_of_date, towns, previous_towns
from with_previous
where towns < previous_towns
