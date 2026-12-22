{# 町丁別の年齢別人口で、区ごとの町丁・丁目の行数が、前の時点から減るのは、次の時点・区だけで、減った行数まで一致しないと落ちる。
   人口 0 の町丁は行が無いので、町名の変更と統合のほか、人口が 0 になった町丁の分も減る。
   町丁が抜けても、区ごとの総数の和は町丁別世帯数・人口の区の合計と合わなくなるので、そちらの検査でも落ちる。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(distinct row_order) as towns
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code
),

with_previous as (
    select
        *,
        lag(towns) over (partition by city_code order by as_of_date) as previous_towns
    from counts
),

exceptions as (
    select *
    from (
        values
        (date '2007-12-31', '27141', 2),
        (date '2008-12-31', '27141', 1),
        (date '2008-12-31', '27143', 1),
        (date '2008-12-31', '27147', 1),
        (date '2010-12-31', '27141', 1),
        (date '2012-12-31', '27141', 1),
        (date '2012-12-31', '27143', 1),
        (date '2014-12-31', '27141', 1),
        (date '2016-12-31', '27141', 2),
        (date '2017-12-31', '27147', 1),
        (date '2021-12-31', '27147', 1),
        (date '2022-12-31', '27141', 2),
        (date '2023-12-31', '27141', 2)
    ) as t (as_of_date, city_code, decrease)
)

select w.as_of_date, w.city_code, w.towns, w.previous_towns
from with_previous as w
left join exceptions as e
    on e.as_of_date = w.as_of_date
    and e.city_code = w.city_code
where w.towns < w.previous_towns
    and (e.as_of_date is null or w.previous_towns - w.towns <> e.decrease)

union all

select e.as_of_date, e.city_code, w.towns, w.previous_towns
from exceptions as e
left join with_previous as w
    on w.as_of_date = e.as_of_date
    and w.city_code = e.city_code
where w.as_of_date is null
    or w.previous_towns - w.towns <> e.decrease
