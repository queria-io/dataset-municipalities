{# 町丁別の年齢別人口で、5 歳階級の和が総数と一致すること（人口・男・女）。秘匿された町丁は、総数を含むすべての値が
   NULL で、秘匿されていない町丁に NULL が無いこと。 #}

select as_of_date, row_order
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having count(population_total) not in (0, 22)
    or count(population_male) <> count(population_total)
    or count(population_female) <> count(population_total)
    or sum(population_total) filter (where age_group <> '総数') is distinct from max(population_total) filter (where age_group = '総数')
    or sum(population_male) filter (where age_group <> '総数') is distinct from max(population_male) filter (where age_group = '総数')
    or sum(population_female) filter (where age_group <> '総数') is distinct from max(population_female) filter (where age_group = '総数')
