{# 町丁別の年齢別人口で、秘匿されていない行（区の合計の行・町丁）の、5 歳階級と年齢不詳の和が総数と一致すること。
   例外は、原典の年齢別人口の和が総数と違う 1989〜1991 年 9 月末の町丁 15 と区の合計の行 1 つだけ
   （時点・区・町丁・差まで限る。例外の行の差が変わっても落ちる）。
   秘匿された町丁の年齢階級は NULL で、和を比べられないので、ward_total の検査で区の合計と照らす。 #}

with by_row as (
    select
        as_of_date,
        city_code,
        row_type,
        street_address,
        max(population_total) filter (where age_group = '総数') as total,
        coalesce(sum(population_total) filter (where age_group <> '総数'), 0) as age_sum,
        count(*) filter (where age_group not in ('総数', '年齢不詳') and population_total is null) as group_nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, row_type, street_address
),

exceptions as (
    select *
    from (
        values
        (date '1989-09-30', '40101', '町丁', '旧門司一丁目', -10),
        (date '1989-09-30', '40101', '町丁', '羽山一丁目', -2),
        (date '1989-09-30', '40106', '町丁', '井堀一丁目', 30),
        (date '1989-09-30', '40106', '町丁', '富野台', 30),
        (date '1989-09-30', '40106', '町丁', '東篠崎二丁目', 3),
        (date '1989-09-30', '40106', '町丁', '片野二丁目', -30),
        (date '1989-09-30', '40106', '町丁', '赤坂一丁目', 10),
        (date '1989-09-30', '40107', '町丁', '中吉田六丁目', 3),
        (date '1989-09-30', '40109', '町丁', '岸の浦二丁目', 1),
        (date '1989-09-30', '40109', '町丁', '野面二丁目', 3),
        (date '1990-09-30', '40107', '町丁', '大字南方', -100),
        (date '1990-09-30', '40108', '町丁', '山路一丁目', 30),
        (date '1991-09-30', '40109', '町丁', '千代ケ崎二丁目', 3),
        (date '1991-09-30', '40109', '町丁', '引野一丁目', -3),
        (date '1991-09-30', '40109', '町丁', '西鳴水一丁目', 1),
        (date '1991-09-30', '40109', '区', null, -2)
    ) as t (as_of_date, city_code, row_type, street_address, difference)
)

select b.as_of_date, b.city_code, b.row_type, b.street_address, b.total, b.age_sum, b.age_sum - b.total as difference
from by_row as b
left join exceptions as e
    on e.as_of_date = b.as_of_date
    and e.city_code = b.city_code
    and e.row_type = b.row_type
    and e.street_address is not distinct from b.street_address
where b.group_nulls = 0
    and b.age_sum - b.total is distinct from coalesce(e.difference, 0)
