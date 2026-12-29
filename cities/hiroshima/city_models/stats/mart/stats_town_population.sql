{{ config(alias='town_population') }}

-- 広島市の町丁目別の世帯数と人口（住民基本台帳。1行 = 時点 × 区の合計または町丁目の1行）
select
    year,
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
