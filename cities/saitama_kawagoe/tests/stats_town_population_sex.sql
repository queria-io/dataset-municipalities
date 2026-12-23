{# 町丁別の世帯数と人口で、値がすべてあり、男 + 女が人口と一致すること。
   町字別の XLSX（リソース 5634）は性別不詳を人口に含むので、その行だけは男 + 女が人口より少ないことを許す。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where household_total is null
    or population_total is null
    or population_male is null
    or population_female is null
    or population_male + population_female > population_total
    or (
        source_url not like '%/resource_download/5634'
        and population_male + population_female <> population_total
    )
