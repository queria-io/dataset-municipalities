{# 年齢階級別人口で、年齢階級の人口の和が、同じ行の総数と一致すること（人口・男・女のそれぞれ）。
   階級は、2007 年までは 38 − 1 = 37 階級（0歳 から 19歳 の 1 歳階級 20 と、20～24歳 から 95～99歳 の 5 歳階級 16 と、100歳以上）、
   2008 年からは 101 階級（0歳 から 99歳、100歳以上）。
   原典が秘匿する町丁目の行は、階級のすべてが NULL（一部だけ NULL の行は無い）。総数は、2010 年からは値があり、
   2009 年までの市区の行以外は NULL か値のいずれか。市と区の行は階級のすべてに値がある。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        row_type,
        count(*) filter (where age_group = '総数') as totals,
        count(*) filter (where age_group <> '総数') as age_groups,
        max(population_total) filter (where age_group = '総数') as total,
        sum(population_total) filter (where age_group <> '総数') as age_total,
        count(population_total) filter (where age_group <> '総数') as age_filled,
        max(population_male) filter (where age_group = '総数') as male,
        sum(population_male) filter (where age_group <> '総数') as age_male,
        count(population_male) filter (where age_group <> '総数') as male_filled,
        max(population_female) filter (where age_group = '総数') as female,
        sum(population_female) filter (where age_group <> '総数') as age_female,
        count(population_female) filter (where age_group <> '総数') as female_filled
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order, row_type
)

select *
from by_row
where totals <> 1
    or age_groups <> case when as_of_date >= date '2008-01-01' then 101 else 37 end
    or age_filled not in (0, age_groups)
    or male_filled not in (0, age_groups)
    or female_filled not in (0, age_groups)
    or (row_type in ('市', '区') and (age_filled = 0 or male_filled = 0 or female_filled = 0))
    or (age_filled > 0 and age_total is distinct from total)
    or (male_filled > 0 and age_male is distinct from male)
    or (female_filled > 0 and age_female is distinct from female)
