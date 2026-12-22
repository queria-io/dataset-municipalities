{# 町丁別の各歳別人口のステージング。年齢の下限・上限と人口を INTEGER に型変換する
   （100歳以上の上限と年齢不詳の下限・上限は空文字なので NULL）。 #}

select
    cast(year as integer) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    age_group,
    cast(nullif(age_from, '') as integer) as age_from,
    cast(nullif(age_to, '') as integer) as age_to,
    cast(population_total as integer) as population_total,
    cast(population_male as integer) as population_male,
    cast(population_female as integer) as population_female,
    source_url
from {{ ref('raw_town_population_by_age') }}
