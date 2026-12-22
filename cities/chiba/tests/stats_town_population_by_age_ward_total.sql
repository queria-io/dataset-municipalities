{# 町丁別の年齢別人口で、時点・区ごとに、区の合計の行が町丁の行の和と一致すること（人口・男・女のそれぞれ）。
   - 総数: 区の合計の行と町丁の総数の和は一致する（差は 0）。秘匿された町丁にも総数はある。
   - 年齢ごと: 秘匿された町丁（1 歳ごとの人口が NULL）の分だけ、区の合計の行が町丁の和より大きい。
     年齢ごとの差は 0 以上で、秘匿された町丁の総数の和以下。差を年齢にわたって足すと、秘匿された町丁の総数の和にちょうど等しい。
     秘匿された町丁が無い区・時点では、差は 0。
   町丁の読み落としで総数の和がずれると落ちる。秘匿されていない町丁の読み落としは、年齢ごとの差の合計が大きくなって落ちる。 #}

with blocks as (
    select
        as_of_date,
        city_code,
        row_type,
        row_order,
        max(population_total) filter (where age_group = '総数') as total,
        max(population_male) filter (where age_group = '総数') as male,
        max(population_female) filter (where age_group = '総数') as female,
        count(population_total) filter (where age_group <> '総数') = 0 as hidden_total,
        count(population_male) filter (where age_group <> '総数') = 0 as hidden_male,
        count(population_female) filter (where age_group <> '総数') = 0 as hidden_female
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, row_type, row_order
),

hidden as (
    select
        as_of_date,
        city_code,
        coalesce(sum(total) filter (where hidden_total), 0) as hidden_total,
        coalesce(sum(male) filter (where hidden_male), 0) as hidden_male,
        coalesce(sum(female) filter (where hidden_female), 0) as hidden_female
    from blocks
    where row_type = '町丁'
    group by as_of_date, city_code
),

by_age as (
    select
        as_of_date,
        city_code,
        age_group,
        sum(population_total) filter (where row_type = '区') - coalesce(sum(population_total) filter (where row_type = '町丁'), 0) as diff_total,
        sum(population_male) filter (where row_type = '区') - coalesce(sum(population_male) filter (where row_type = '町丁'), 0) as diff_male,
        sum(population_female) filter (where row_type = '区') - coalesce(sum(population_female) filter (where row_type = '町丁'), 0) as diff_female,
        count(*) filter (where row_type = '区') as ward_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, age_group
),

by_ward as (
    select
        a.as_of_date,
        a.city_code,
        sum(a.diff_total) filter (where a.age_group <> '総数') as ages_total,
        sum(a.diff_male) filter (where a.age_group <> '総数') as ages_male,
        sum(a.diff_female) filter (where a.age_group <> '総数') as ages_female,
        any_value(h.hidden_total) as hidden_total,
        any_value(h.hidden_male) as hidden_male,
        any_value(h.hidden_female) as hidden_female
    from by_age as a
    inner join hidden as h
        on h.as_of_date = a.as_of_date
        and h.city_code = a.city_code
    group by a.as_of_date, a.city_code
)

select a.as_of_date, a.city_code, a.age_group, a.diff_total, a.diff_male, a.diff_female, h.hidden_total, h.hidden_male, h.hidden_female
from by_age as a
inner join hidden as h
    on h.as_of_date = a.as_of_date
    and h.city_code = a.city_code
where a.ward_rows <> 1
    or (
        a.age_group = '総数'
        and (a.diff_total is distinct from 0 or a.diff_male is distinct from 0 or a.diff_female is distinct from 0)
    )
    or (
        a.age_group <> '総数'
        and (
            a.diff_total is null or a.diff_total not between 0 and h.hidden_total
            or a.diff_male is null or a.diff_male not between 0 and h.hidden_male
            or a.diff_female is null or a.diff_female not between 0 and h.hidden_female
        )
    )

union all

select as_of_date, city_code, null as age_group, ages_total, ages_male, ages_female, hidden_total, hidden_male, hidden_female
from by_ward
where ages_total is distinct from hidden_total
    or ages_male is distinct from hidden_male
    or ages_female is distinct from hidden_female
