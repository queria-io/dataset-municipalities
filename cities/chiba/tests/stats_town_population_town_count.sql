{# 町丁別の世帯数と人口で、区ごとの町丁の行数が、前の時点より減らないこと。
   人口 0 の町丁も行に残るので、行数は町名の変更と統合のとき以外は減らない。町丁の行が抜けても、人口 0 の町丁なら
   区の合計との差は変わらないので、行数でも確かめる。
   実データで減るのは次の 3 つだけで、減った行数まで一致しないと落ちる。
   2012 年 12 月末の若葉区（桜木町の 1 行）、2017 年 12 月末の中央区（蘇我町1丁目の 1 行）、2017 年 12 月末の花見川区
   （9 行。「花見川」と「花見川1」〜「花見川9」の 10 行が、この時点だけ 1 行の「花見川」にまとめられている）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(*) as towns
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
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
        (date '2012-12-31', '12104', 1),
        (date '2017-12-31', '12101', 1),
        (date '2017-12-31', '12102', 9)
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
