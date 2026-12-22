{# 町丁別の世帯数と人口のステージング。世帯数・人口を INTEGER に型変換する（原典に欠損は無く、読めない値はエラーになる）。 #}

select
    cast(year as integer) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    cast(household_total as integer) as household_total,
    cast(population_total as integer) as population_total,
    cast(population_male as integer) as population_male,
    cast(population_female as integer) as population_female,
    source_url
from {{ ref('raw_town_population') }}
