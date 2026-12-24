{# 町丁別の年齢別人口のステージング。年齢の下限・上限と人口を INTEGER に型変換する
   （「総数」の下限・上限と「110歳以上」の上限は NULL。原典に男女別の年齢の列が無い時点の男・女も NULL）。 #}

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
