{# 年齢階級別人口で、時点・区ごとに町丁目の行の階級の和が区の行と、区の行の階級の和が市の行と一致すること（人口・男・女のそれぞれ）。
   2009 年までは、秘匿された町丁目の人数が合算先の町丁目の階級に含まれるので、階級ごとに町丁目の和が区の行と一致する。
   2010 年からは、秘匿された町丁目（人口・男・女のそれぞれで、階級がすべて NULL で総数だけに値がある行）の人数が、どの町丁目の階級にも含まれない。
   そのため階級ごとの差（区の行 − 町丁目の和）は 0 以上で秘匿された町丁目の総数以下であり、
   全階級の差の和が、秘匿された町丁目の総数の和と一致する。町丁目を 1 つ落とす、階級の行を 1 つ落とす、値を 1 つ変えると、
   階級の差の和が秘匿された町丁目の総数の和からずれて落ちる。例外は無い。 #}

with age as (
    select * from {{ ref('town_population_by_age') }}
),

by_row as (
    select
        as_of_date,
        city_code,
        count(population_total) filter (where age_group <> '総数') as total_filled,
        count(population_male) filter (where age_group <> '総数') as male_filled,
        count(population_female) filter (where age_group <> '総数') as female_filled,
        max(population_total) filter (where age_group = '総数') as total,
        max(population_male) filter (where age_group = '総数') as male,
        max(population_female) filter (where age_group = '総数') as female
    from age
    where row_type = '町丁目'
    group by as_of_date, city_code, row_order
),

secret as (
    select
        as_of_date,
        city_code,
        coalesce(sum(total) filter (where total_filled = 0), 0) as secret_total,
        coalesce(sum(male) filter (where male_filled = 0), 0) as secret_male,
        coalesce(sum(female) filter (where female_filled = 0), 0) as secret_female
    from by_row
    group by as_of_date, city_code
),

by_group as (
    select
        as_of_date,
        city_code,
        age_group,
        coalesce(sum(population_total) filter (where row_type = '区'), 0) - coalesce(sum(population_total) filter (where row_type = '町丁目'), 0) as diff_total,
        coalesce(sum(population_male) filter (where row_type = '区'), 0) - coalesce(sum(population_male) filter (where row_type = '町丁目'), 0) as diff_male,
        coalesce(sum(population_female) filter (where row_type = '区'), 0) - coalesce(sum(population_female) filter (where row_type = '町丁目'), 0) as diff_female,
        count(*) filter (where row_type = '区') as ward_rows
    from age
    where row_type in ('区', '町丁目') and age_group <> '総数'
    group by as_of_date, city_code, age_group
),

by_ward as (
    select
        g.as_of_date,
        g.city_code,
        count(*) as groups,
        min(g.ward_rows) as min_ward_rows,
        max(g.ward_rows) as max_ward_rows,
        min(g.diff_total) as min_total,
        min(g.diff_male) as min_male,
        min(g.diff_female) as min_female,
        max(g.diff_total) as max_total,
        max(g.diff_male) as max_male,
        max(g.diff_female) as max_female,
        sum(g.diff_total) as sum_total,
        sum(g.diff_male) as sum_male,
        sum(g.diff_female) as sum_female,
        coalesce(any_value(s.secret_total), 0) as secret_total,
        coalesce(any_value(s.secret_male), 0) as secret_male,
        coalesce(any_value(s.secret_female), 0) as secret_female
    from by_group as g
    left join secret as s on s.as_of_date = g.as_of_date and s.city_code = g.city_code
    group by g.as_of_date, g.city_code
),

city as (
    select
        as_of_date,
        age_group,
        sum(population_total) filter (where row_type = '市') as city_total,
        sum(population_total) filter (where row_type = '区') as ward_total,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '区') as ward_female
    from age
    where row_type in ('市', '区')
    group by as_of_date, age_group
)

select as_of_date, city_code, 'ward' as level, sum_total, secret_total
from by_ward
where min_ward_rows <> 1 or max_ward_rows <> 1
    or min_total < 0 or min_male < 0 or min_female < 0
    or max_total > secret_total or max_male > secret_male or max_female > secret_female
    or sum_total <> secret_total or sum_male <> secret_male or sum_female <> secret_female

union all

select as_of_date, null, concat('city ', age_group), city_total, ward_total
from city
where city_total is distinct from ward_total
    or city_male is distinct from ward_male
    or city_female is distinct from ward_female
