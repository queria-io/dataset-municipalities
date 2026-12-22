{# 年齢階級別人口で、年齢階級の人口の和が、同じ行の総数と一致すること（人口・男・女のそれぞれ）。
   階級は、2011年までは 5 歳階級 17 階級（0～4歳 から 75～79歳、80歳以上）、2012年からは 1 歳階級 101 階級（0歳 から 99歳、100歳以上）。
   原典が秘匿する町丁目の行は、総数と階級のすべてが NULL（一部だけ NULL の行は無い）。男女別の人口があるのは、
   市・区・本区・支所・出張所の行だけで、町丁目の行は男女別の階級がすべて NULL。 #}

with by_row as (
    select
        as_of_date,
        row_order,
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
    group by as_of_date, row_order
)

select *
from by_row
where totals <> 1
    or age_groups <> case when year(as_of_date) >= 2012 then 101 else 17 end
    or age_filled not in (0, age_groups)
    or male_filled not in (0, age_groups)
    or female_filled not in (0, age_groups)
    or (age_filled = 0 and total is not null)
    or (age_filled > 0 and age_total is distinct from total)
    or (male_filled > 0 and age_male is distinct from male)
    or (female_filled > 0 and age_female is distinct from female)
