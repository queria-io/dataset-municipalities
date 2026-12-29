{# 町丁別の年齢別人口の総数の行が、町丁別の世帯数と人口（town_population）の同じ時点・区・町丁の人口と対応すること。
   人口の表の町丁は、丁目に分けない町の行と丁目の行（丁目に分けた町の合計の行を除く）。
   原典の年齢別人口は、数値を別の町丁に含めた町丁（原典の注記「○○の数値は△△へ含めています」）の行が無く、
   含め先の町丁の値が人口の表より大きい。そのため、時点・区ごとに次のことを確かめる。
   - 年齢別人口にだけある町丁は無い
   - 人口の表にしかない町丁（含めた町丁）の人口の和（男女計・男・女のそれぞれ）が、両方にある町丁の差（年齢別 - 人口の表）の和と一致する
   - 人口が一致しない町丁は、差が正で、人口の表にしかない町丁の数以下
   - 一致する町丁は、男女計・男・女のすべてが一致する
   町丁の人口の取り違えや、1 人の違いでも落ちる。 #}

with parents as (
    select
        *,
        coalesce(lead(row_type) over (partition by as_of_date, city_code order by row_order) = '丁目', false) as has_children
    from {{ ref('stats_town_population') }}
    where row_type <> '区'
),

town as (
    select as_of_date, city_code, street_address, population_total, population_male, population_female
    from parents
    where not (row_type = '町丁目' and has_children)
),

age as (
    select as_of_date, city_code, street_address, population_total, population_male, population_female
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
),

joined as (
    select
        coalesce(a.as_of_date, t.as_of_date) as as_of_date,
        coalesce(a.city_code, t.city_code) as city_code,
        a.street_address as age_town,
        t.street_address as town_town,
        a.population_total as age_total,
        t.population_total as town_total,
        a.population_male - t.population_male as diff_male,
        a.population_female - t.population_female as diff_female,
        t.population_male as town_male,
        t.population_female as town_female
    from age as a
    full outer join town as t
        on t.as_of_date = a.as_of_date
        and t.city_code = a.city_code
        and t.street_address = a.street_address
),

by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where town_town is null) as age_only,
        count(*) filter (where age_town is null) as hidden_towns,
        coalesce(sum(town_total) filter (where age_town is null), 0) as hidden_total,
        count(*) filter (where age_town is not null and town_town is not null and age_total <> town_total) as changed_towns,
        coalesce(sum(age_total - town_total) filter (where age_town is not null and town_town is not null), 0) as diff_total,
        coalesce(sum(age_total - town_total) filter (where age_town is not null and town_town is not null and age_total < town_total), 0) as negative_total,
        coalesce(sum(diff_male) filter (where age_town is not null and town_town is not null), 0) as diff_male,
        coalesce(sum(town_male) filter (where age_town is null), 0) as hidden_male,
        coalesce(sum(diff_female) filter (where age_town is not null and town_town is not null), 0) as diff_female,
        coalesce(sum(town_female) filter (where age_town is null), 0) as hidden_female,
        count(*) filter (
            where age_town is not null and town_town is not null and age_total = town_total and (diff_male <> 0 or diff_female <> 0)
        ) as sex_differs
    from joined
    group by as_of_date, city_code
)

select *
from by_ward
where age_only > 0
    or diff_total <> hidden_total
    or diff_male <> hidden_male
    or diff_female <> hidden_female
    or negative_total < 0
    or changed_towns > hidden_towns
    or sex_differs > 0
