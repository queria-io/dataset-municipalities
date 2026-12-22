{# 町丁別の年齢別人口で、区の合計の行・町丁のどの行にも、総数・5 歳階級 18 階級（0～4歳 から 85歳以上）・年齢不詳の 20 行が
   1 行ずつそろっていること。年齢の行の読み落としで落ちる。
   年齢階級の値は、秘匿された町丁では 18 階級すべてが NULL、それ以外ではすべて数値であること（一部だけ NULL は落ちる）。
   年齢不詳の値は、秘匿された町丁でも数値のことがある（NULL の行もある）。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        count(*) as ages,
        count(distinct age_group) as distinct_groups,
        count(*) filter (where age_group = '総数') as totals,
        count(*) filter (where age_group = '年齢不詳') as unknowns,
        count(*) filter (where age_group not in ('総数', '年齢不詳')) as groups,
        count(*) filter (where age_group not in ('総数', '年齢不詳') and population_total is null) as group_nulls,
        count(*) filter (where age_group = '総数' and population_total is null) as total_nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order
)

select *
from by_row
where ages <> 20
    or distinct_groups <> 20
    or totals <> 1
    or unknowns <> 1
    or groups <> 18
    or group_nulls not in (0, 18)
    or total_nulls <> 0
