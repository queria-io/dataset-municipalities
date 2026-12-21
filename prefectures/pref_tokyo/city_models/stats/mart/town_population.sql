-- 住民基本台帳による町丁別の世帯数と人口（東京都・各年1月1日。1行 = 年 × 原典の1行）
select
    year,
    make_date(year, 1, 1) as as_of_date,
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
from {{ ref('stg_town_population') }}
order by year, row_order
