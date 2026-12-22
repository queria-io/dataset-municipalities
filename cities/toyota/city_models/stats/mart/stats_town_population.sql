-- 豊田市の町丁字別の世帯数と人口（住民基本台帳。1行 = 時点 × 全市・地区・町の合計または丁目・字の1行）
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
