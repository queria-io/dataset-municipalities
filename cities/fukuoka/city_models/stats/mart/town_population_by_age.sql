-- 福岡市の公称町別・5歳階級別の人口（日本人の住民基本台帳・各年9月末。1行 = 集計時点 × 公称町 × 5歳階級）
select
    year,
    as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    age_group,
    age_from,
    age_to,
    population_total,
    population_male,
    population_female,
    source_url
from {{ ref('stg_town_population_by_age') }}
order by as_of_date, row_order, age_from nulls first
