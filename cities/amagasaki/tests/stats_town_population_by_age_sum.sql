{# 町丁別の年齢別人口で、秘匿されていない行（全市・地区の合計の行と、総数が数値で年齢階級にも NULL が無い町丁）の、
   5 歳階級の和が総数と一致すること。例外は無い。
   年齢階級の列の読み違いや、行の読み違いがあると落ちる。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        row_type,
        any_value(street_address) as street_address,
        max(population_total) filter (where age_group = '総数') as total,
        sum(population_total) filter (where age_group <> '総数') as age_sum,
        count(*) filter (where population_total is null) as nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order, row_type
)

select as_of_date, row_order, row_type, street_address, total, age_sum, age_sum - total as difference
from by_row
where nulls = 0
    and age_sum is distinct from total
