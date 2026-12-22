{# 年齢階級別人口で、各区の町丁目の行の和が区の合計の行と、年齢階級（と総数）ごとに合うこと（男・女のそれぞれ）。
   原典の注記のとおり、区の合計と町丁の合計は一致しない（秘匿の町丁目は合算されず、区の合計にだけ入る）。
   差（区の合計 − 町丁目の和）は、年齢階級（総数以外）の行では -20 以上 20 以下であること（全時点で -1〜19）。
   総数の行では -20 以上で、その区の総数の 1% 以下であること（全時点で、最小は男 -12・女 -7、最大は区の総数の 0.45%）。 #}

with by_group as (
    select
        as_of_date,
        city_code,
        age_group,
        max(population_male) filter (where row_type = '区') as ward_male,
        max(population_female) filter (where row_type = '区') as ward_female,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_female) filter (where row_type = '町丁目') as town_female,
        count(*) filter (where row_type = '区') as ward_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, age_group
),

with_total as (
    select
        g.*,
        t.ward_male as total_male,
        t.ward_female as total_female
    from by_group as g
    inner join by_group as t on t.as_of_date = g.as_of_date and t.city_code = g.city_code and t.age_group = '総数'
)

select as_of_date, city_code, age_group, ward_male, town_male, ward_female, town_female
from with_total
where ward_rows <> 1
    or ward_male - town_male not between -20 and case when age_group = '総数' then total_male * 0.01 else 20 end
    or ward_female - town_female not between -20 and case when age_group = '総数' then total_female * 0.01 else 20 end
