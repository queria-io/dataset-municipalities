{# 町丁別の年齢別人口で、どの行も男 + 女が男女計と一致すること。 #}

select as_of_date, row_order, age_group
from {{ ref('stats_town_population_by_age') }}
where population_male + population_female <> population_total
