{# 年齢階級別人口で、年齢階級の人口の和が、同じ行の総数と一致すること（男・女のそれぞれ）。
   原典が人口を秘匿する行は、2 通りある。総数も階級もすべて NULL の行と、総数があって階級がすべて NULL の行（人口が小さい
   町丁目で、年齢別を秘匿する）。階級の一部だけが NULL の行、男だけが秘匿の行（男の総数が NULL で女がある行）は無い。
   階級は、2019年までが 0歳 から 99歳 と 100歳以上 の 101 階級、2020年からが 0歳 から 119歳 と 120歳以上 の 121 階級。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        count(*) filter (where age_group = '総数') as totals,
        count(*) filter (where age_group <> '総数') as age_groups,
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
    or age_groups <> case when year(as_of_date) >= 2020 then 121 else 101 end
    or male_filled not in (0, age_groups)
    or female_filled not in (0, age_groups)
    or (male is null) <> (female is null)
    or (male_filled > 0 and age_male is distinct from male)
    or (female_filled > 0 and age_female is distinct from female)
    or (male_filled > 0 and male is null)
