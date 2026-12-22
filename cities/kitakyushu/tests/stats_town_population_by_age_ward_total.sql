{# 町丁別の年齢別人口で、時点・区ごとに、区の合計の行の年齢の和 = 秘匿されていない町丁の年齢の和 + 秘匿された町丁の総数 であること。
   年齢別人口は、世帯数が少ない町丁（と、それとの関連で選ばれた町丁）の年齢階級を秘匿し（NULL）、その人口を近隣に合算せず、
   区の合計の行には含める。秘匿された町丁の人口は総数にあるので、区の合計の行の年齢の和との差と一致する。
   町丁の読み落としや、区の読み違いで和がずれると落ちる（秘匿された町丁を落としても、されていない町丁を落としても）。
   1989 年 9 月末と 1990 年 9 月末は区の合計の行が無いので比べない。
   例外は、原典の年齢別人口の和が総数と違う 1991 年 9 月末の八幡西区（差 -3。sum の検査の例外と同じ町丁と区の合計の行の差の和）だけ。
   5 歳階級ごとにも、区の合計が秘匿されていない町丁の和以上であること。 #}

with by_row as (
    select
        as_of_date,
        city_code,
        row_type,
        max(population_total) filter (where age_group = '総数') as total,
        coalesce(sum(population_total) filter (where age_group <> '総数'), 0) as age_sum,
        count(*) filter (where age_group not in ('総数', '年齢不詳') and population_total is null) > 0 as suppressed
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, row_type, row_order
),

by_ward as (
    select
        as_of_date,
        city_code,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(age_sum) filter (where row_type = '区') as ward_age,
        sum(age_sum) filter (where row_type = '町丁' and not suppressed) as open_age,
        coalesce(sum(total) filter (where row_type = '町丁' and suppressed), 0) as hidden_total
    from by_row
    group by as_of_date, city_code
),

by_group as (
    select
        a.as_of_date,
        a.city_code,
        a.age_group,
        a.population_total as ward_value,
        sum(t.population_total) as open_value
    from {{ ref('town_population_by_age') }} as a
    inner join {{ ref('town_population_by_age') }} as t
        on t.as_of_date = a.as_of_date
        and t.city_code = a.city_code
        and t.age_group = a.age_group
        and t.row_type = '町丁'
    where a.row_type = '区'
        and a.age_group <> '総数'
    group by a.as_of_date, a.city_code, a.age_group, a.population_total
)

select as_of_date, city_code, ward_age, open_age, hidden_total, ward_age - open_age - hidden_total as difference, null as age_group
from by_ward
where ward_rows = 1
    and ward_age - open_age - hidden_total <> case when as_of_date = date '1991-09-30' and city_code = '40109' then -3 else 0 end

union all

select as_of_date, city_code, ward_value, open_value, null, null, age_group
from by_group
where ward_value < open_value

union all

select as_of_date, city_code, null, null, null, null, 'ward_rows ' || ward_rows
from by_ward
where ward_rows > 1
