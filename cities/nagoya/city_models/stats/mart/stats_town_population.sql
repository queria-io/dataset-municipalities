-- 名古屋市の学区別、町丁目別の世帯数と人口（公簿人口・各年1月1日。1行 = 年 × 原典の区・学区・町丁目の1行）
select
    year,
    make_date(year, 1, 1) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    school_district,
    street_address,
    household_total,
    population_total,
    population_male,
    population_female,
    source_url
from {{ ref('stg_stats_town_population') }}
order by year, row_order
