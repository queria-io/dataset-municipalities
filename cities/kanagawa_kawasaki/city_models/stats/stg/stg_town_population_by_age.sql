{# 町丁別の年齢階級別人口のステージング。年齢の下限・上限と人口を INTEGER に型変換する
   （原典の '-'・X（秘匿）と空欄は NULL。100歳以上の上限、総数・年齢不詳の下限と上限も NULL）。
   区の合計の行は町丁の名前が空なので NULL。 #}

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
from {{ ref('raw_town_population_by_age') }}
