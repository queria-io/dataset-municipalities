{# 町丁別の年齢別人口で、どの行も年齢階級の和が総数と一致し、男女別の値が無いこと（原典に年齢の男女別は無い）。
   年齢の行の読み落としや、値の読み違いで落ちる。 #}

select
    as_of_date,
    row_order,
    max(street_address) as street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group = '総数')
        is distinct from sum(population_total) filter (where age_group <> '総数')
    or count(population_total) <> count(*)
    or count(population_male) + count(population_female) > 0
