{# 町丁別の年齢別人口で、町丁の行の和が市の行と、年齢ごとに一致すること（人口・男・女）。
   値が NULL の町丁がある年齢は、町丁の和が市の行以下であること。 #}

select as_of_date, age_group
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, age_group
having case when count(*) filter (where row_type = '町丁' and population_total is null) = 0
        then sum(population_total) filter (where row_type = '町丁') is distinct from sum(population_total) filter (where row_type = '市')
        else coalesce(sum(population_total) filter (where row_type = '町丁'), 0) > sum(population_total) filter (where row_type = '市') end
    or case when count(*) filter (where row_type = '町丁' and population_male is null) = 0
        then sum(population_male) filter (where row_type = '町丁') is distinct from sum(population_male) filter (where row_type = '市')
        else coalesce(sum(population_male) filter (where row_type = '町丁'), 0) > sum(population_male) filter (where row_type = '市') end
    or case when count(*) filter (where row_type = '町丁' and population_female is null) = 0
        then sum(population_female) filter (where row_type = '町丁') is distinct from sum(population_female) filter (where row_type = '市')
        else coalesce(sum(population_female) filter (where row_type = '町丁'), 0) > sum(population_female) filter (where row_type = '市') end
