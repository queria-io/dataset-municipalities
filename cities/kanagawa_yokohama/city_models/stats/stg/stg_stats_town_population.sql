{# 町丁別の世帯数と人口のステージング。集計時点を DATE に型変換する（原典が秘匿する町丁目・丁目の世帯数・人口は NULL）。
   street_address は、町丁目の行が町丁目の名前、丁目の行が親の町丁目の名前に丁目をつなげた値、市と区の行が NULL。 #}

select
    cast(year as integer) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    nullif(street_address, '') as street_address,
    household_total,
    population_total,
    population_male,
    population_female,
    source_url
from {{ ref('raw_stats_town_population') }}
