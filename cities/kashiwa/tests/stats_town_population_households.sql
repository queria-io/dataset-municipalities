{# 世帯数が NULL なのは、2020-03-31 の 43 町丁だけであること。人口があるのに世帯数が 0 の町丁が無いこと。 #}

select as_of_date, count(*) as rows_
from {{ ref('stats_town_population') }}
where household_total is null
group by as_of_date
having as_of_date <> date '2020-03-31' or count(*) <> 43

union all

select date '2020-03-31', 0
where not exists (select 1 from {{ ref('stats_town_population') }} where as_of_date = date '2020-03-31' and household_total is null)

union all

select as_of_date, 1
from {{ ref('stats_town_population') }}
where household_total = 0 and population_total <> 0 and source_url like '%/documents/24756/%'
