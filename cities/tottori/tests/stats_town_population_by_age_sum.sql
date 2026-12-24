{# 町丁別の年齢別人口で、階級を公表している行は 5 歳階級と 100歳以上の和が総数と一致し（人口・男・女）、
   階級を秘匿した行はすべての階級が NULL であること。総数はどの行にもあること。
   年齢の行の読み落としや、値の読み違いで落ちる。 #}

select
    as_of_date,
    row_order,
    max(street_address) as street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having
    count(population_total) filter (where age_group = '総数') <> 1
    or (
        count(population_total) filter (where age_group <> '総数') > 0
        and (
            count(population_total) <> count(*)
            or sum(population_total) filter (where age_group = '総数')
                is distinct from sum(population_total) filter (where age_group <> '総数')
            or sum(population_male) filter (where age_group = '総数')
                is distinct from sum(population_male) filter (where age_group <> '総数')
            or sum(population_female) filter (where age_group = '総数')
                is distinct from sum(population_female) filter (where age_group <> '総数')
        )
    )
    or (
        count(population_total) filter (where age_group <> '総数') = 0
        and count(population_male) + count(population_female) > 2
    )
