{# 町丁目別の世帯数と人口で、区ごとの町丁目の行数が、前の時点より 3 以上減らないこと。
   秘匿された町丁目（値が NULL）の行が抜けても、区の合計との差は変わらないので、行数でも確かめる。
   実データで減るのは、町の合併や区域の変更による 1〜2 行（最大 2）。
   例外は、2005 年 12 月末の安佐南区（5 行。町の区域の変更）と、2012 年 12 月末の佐伯区・2013 年 12 月末の安芸区
   （原典の 2012 年 12 月末の CSV で、佐伯区の 10 町丁目の区名が安芸区になっているため、佐伯区が 9、安芸区が 10 減る）。 #}

with counts as (
    select
        as_of_date,
        city_code,
        count(*) as towns
    from {{ ref('town_population') }}
    where row_type = '町丁目'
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
        (date '2005-12-31', '34105'),
        (date '2012-12-31', '34108'),
        (date '2013-12-31', '34107')
    ) as t (as_of_date, city_code)
)

select w.as_of_date, w.city_code, w.towns, w.previous_towns
from with_previous as w
left join exceptions as e
    on e.as_of_date = w.as_of_date
    and e.city_code = w.city_code
where e.as_of_date is null
    and w.towns < w.previous_towns - 2
