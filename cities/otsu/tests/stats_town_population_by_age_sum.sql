{# 町丁別の年齢別人口で、5 歳階級の和が総数の行と一致し（人口・男・女）、どの行も男 + 女が人口と一致すること。
   秘匿の町丁は全部の行が NULL。 #}

select as_of_date, row_order, 'sum' as problem
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having sum(population_total) filter (where age_group <> '総数') is distinct from max(population_total) filter (where age_group = '総数')
    or sum(population_male) filter (where age_group <> '総数') is distinct from max(population_male) filter (where age_group = '総数')
    or sum(population_female) filter (where age_group <> '総数') is distinct from max(population_female) filter (where age_group = '総数')
    or count(population_total) not in (0, count(*))

union all

select as_of_date, row_order, 'sex'
from {{ ref('stats_town_population_by_age') }}
where population_male + population_female is distinct from population_total
