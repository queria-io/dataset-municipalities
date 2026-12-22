{# 年齢（5歳階級）別人口で、5 歳階級の人口の和が総数と一致すること。町丁目の行には、原典が「x」（秘匿）とする行があり、
   その行は 5 歳階級がすべて NULL で、総数だけがある（一部だけ NULL の行は無い）。そのため、
   5 歳階級が NULL の行は、すべてが NULL であること。
   1998年から 2026年までの全時点・全行で、NULL でない行の和は総数と一致していて、例外はない。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        max(population_total) filter (where age_group = '総数') as total,
        sum(population_total) filter (where age_group <> '総数') as age_sum,
        count(*) filter (where age_group <> '総数') as age_groups,
        count(*) filter (where age_group <> '総数' and population_total is null) as age_nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order
)

select *
from by_row
where total is null
    or age_groups <> 21
    or age_nulls not in (0, age_groups)
    or (age_nulls = 0 and age_sum <> total)
