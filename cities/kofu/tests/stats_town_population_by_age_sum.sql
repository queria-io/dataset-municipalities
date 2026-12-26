{# 町丁別の年齢別人口で、どの行（市・町丁）も、各歳と 100歳以上の和が総数と一致すること（人口・男・女）。
   値を NULL にする町は、その列の年齢の行がすべて NULL であること（男女計は、男か女が NULL なら NULL）。 #}

select as_of_date, row_order
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order
having case when count(population_total) filter (where age_group <> '総数') = 0
        then false
        else count(*) filter (where population_total is null) > 0
            or sum(population_total) filter (where age_group = '総数')
                is distinct from sum(population_total) filter (where age_group <> '総数') end
    or case when count(population_male) filter (where age_group <> '総数') = 0
        then false
        else count(*) filter (where population_male is null) > 0
            or sum(population_male) filter (where age_group = '総数')
                is distinct from sum(population_male) filter (where age_group <> '総数') end
    or case when count(population_female) filter (where age_group <> '総数') = 0
        then false
        else count(*) filter (where population_female is null) > 0
            or sum(population_female) filter (where age_group = '総数')
                is distinct from sum(population_female) filter (where age_group <> '総数') end
