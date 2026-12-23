{# 両方のテーブルにある時点は、町丁の総数（人口・男・女）が一致し、町丁の集合が同じであること。
   月末の CSV から作る時点の町丁は、年齢別の秘匿と値が違うので、年齢別の CSV から作った行だけを比べる。 #}

with population as (
    select * from {{ ref('stats_town_population') }} where row_type = '町丁' and source_url like '%/documents/24756/%'
),

ages as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数' and as_of_date in (select as_of_date from population)
)

select
    coalesce(p.as_of_date, a.as_of_date) as as_of_date,
    coalesce(p.street_address, a.street_address) as street_address
from population as p
full join ages as a using (as_of_date, street_address)
where p.as_of_date is null or a.as_of_date is null
    or p.population_total is distinct from a.population_total
    or p.population_male is distinct from a.population_male
    or p.population_female is distinct from a.population_female
