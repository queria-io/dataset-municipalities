{# 町丁字別の年齢別人口のステージング。年齢の下限・上限と人口を INTEGER に型変換する
   （原典の空欄は NULL。「総数」の下限・上限と「100歳以上」の上限も NULL）。
   行はすべて丁目・字・町名のみの行と、それらを持たない町の行。 #}

select
    cast(year as integer) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    nullif(street_address, '') as street_address,
    age_group,
    {{ stats_integer('age_from') }} as age_from,
    {{ stats_integer('age_to') }} as age_to,
    {{ stats_integer('population_total') }} as population_total,
    {{ stats_integer('population_male') }} as population_male,
    {{ stats_integer('population_female') }} as population_female,
    source_url
from {{ ref('raw_stats_town_population_by_age') }}
