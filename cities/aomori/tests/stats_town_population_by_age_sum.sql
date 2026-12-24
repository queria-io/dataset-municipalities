{# 町丁別の年齢別人口で、どの町丁も、0～4歳から 95～99歳の 5 歳階級と 100歳以上の和が総数の行と一致すること。
   原典に総数の列は無く、総数は pipelines の age_rows が階級の和で作るので、この検査は行の組み立ての確認。
   原典との照合は stats_town_population_by_age_match。男女別の値は NULL。 #}

select
    as_of_date,
    row_order,
    max(street_address) as street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group = '総数')
        is distinct from sum(population_total) filter (where age_group <> '総数')
    or sum(population_male) filter (where age_group = '総数')
        is distinct from sum(population_male) filter (where age_group <> '総数')
    or sum(population_female) filter (where age_group = '総数')
        is distinct from sum(population_female) filter (where age_group <> '総数')
