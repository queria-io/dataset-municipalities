{# 町丁別の世帯数と人口のステージング。世帯数・人口を INTEGER に型変換する
   （記載をさし控えた値と、原典の誤りで NULL にした値は NULL）。全市の行は町丁の名前が空なので NULL。 #}

select
    cast(year as integer) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    nullif(street_address, '') as street_address,
    {{ stats_integer('household_total') }} as household_total,
    {{ stats_integer('population_total') }} as population_total,
    {{ stats_integer('population_male') }} as population_male,
    {{ stats_integer('population_female') }} as population_female,
    source_url
from {{ ref('raw_stats_town_population') }}
