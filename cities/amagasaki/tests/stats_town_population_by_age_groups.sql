{# 町丁別の年齢別人口で、全市の合計・地区の合計・町丁のどの行にも、総数と 5 歳階級 16 階級（0～4歳 から 75歳以上）の 17 行が
   1 行ずつそろっていること。年齢の行の読み落としで落ちる。
   全市・地区の合計の行は、どの値も数値であること。
   町丁の行は、総数が数値のときは年齢階級もすべて数値、総数が NULL（秘匿）のときは年齢階級のすべてが NULL であること。
   例外は、原典が 0 を「-」と書く時点で、秘匿の x と 0 が同じ行に混ざる 2025 年 3 月末の 2 町丁
   （総数が NULL で、年齢階級の一部だけが NULL。時点・町丁・NULL の数まで限る。対象が無くなっても落ちる）。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        row_type,
        any_value(street_address) as street_address,
        count(*) as ages,
        count(distinct age_group) as distinct_groups,
        count(*) filter (where age_group = '総数') as totals,
        count(*) filter (where age_group <> '総数') as groups,
        count(*) filter (where age_group <> '総数' and population_total is null) as group_nulls,
        count(*) filter (where age_group = '総数' and population_total is null) as total_nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order, row_type
),

exceptions as (
    select *
    from (
        values
        (date '2025-03-31', '西高洲町', 6),
        (date '2025-03-31', '大浜町1丁目', 5)
    ) as t (as_of_date, street_address, group_nulls)
)

select b.as_of_date, b.row_order, b.row_type, b.street_address, b.ages, b.group_nulls, b.total_nulls
from by_row as b
left join exceptions as e
    on e.as_of_date = b.as_of_date
    and e.street_address = b.street_address
    and b.row_type = '町丁'
where b.ages <> 17
    or b.distinct_groups <> 17
    or b.totals <> 1
    or b.groups <> 16
    or (
        e.as_of_date is null
        and (
            (b.row_type <> '町丁' and (b.group_nulls <> 0 or b.total_nulls <> 0))
            or (b.row_type = '町丁' and b.total_nulls = 0 and b.group_nulls <> 0)
            or (b.row_type = '町丁' and b.total_nulls = 1 and b.group_nulls <> 16)
        )
    )
    or (e.as_of_date is not null and (b.total_nulls <> 1 or b.group_nulls <> e.group_nulls))

union all

select e.as_of_date, null, '町丁', e.street_address, null, e.group_nulls, null
from exceptions as e
where not exists (
    select 1 from by_row as b
    where b.as_of_date = e.as_of_date and b.street_address = e.street_address and b.row_type = '町丁'
)
