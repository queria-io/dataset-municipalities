{{ config(alias='town_population') }}

-- 札幌市の町名・条丁目別の世帯数と人口（住民基本台帳人口・毎年1・4・7・10月1日。1行 = 時点 × 原典の1行）
select
    year(as_of_date) as year,
    as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    household_total,
    population_total,
    population_male,
    population_female,
    source_url
from {{ ref('stg_stats_town_population') }}
order by as_of_date, row_order
