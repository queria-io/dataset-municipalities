{# 公称町別の世帯数と人口のステージング。年と世帯数・人口を INTEGER に、集計時点を DATE に型変換する（原典の '-' と空欄は NULL）。
   行の区分は 区（区の合計）と 町丁（公称町）。町丁の名前は区の名前を含まず、区の合計の行は NULL。 #}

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
