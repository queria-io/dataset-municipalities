{{ config(alias='town_population') }}

-- 福岡市の公称町別の世帯数と人口（日本人の住民基本台帳。1行 = 集計時点 × 区の合計または公称町）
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
