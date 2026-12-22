-- 神戸市の町丁目別の年齢階級別人口（住民基本台帳・各年12月末。1行 = 時点 × 原典の1行 × 年齢階級。2011年まで5歳階級、2012年から1歳階級）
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
