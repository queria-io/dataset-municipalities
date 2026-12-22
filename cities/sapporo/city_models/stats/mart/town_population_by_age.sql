-- 札幌市の町名・条丁目別の年齢（5歳階級）別人口（住民基本台帳人口・毎年10月1日。1行 = 時点 × 原典の1行 × 年齢階級）
select
    year(as_of_date) as year,
    as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    street_address,
    age_group,
    population,
    source_url
from {{ ref('stg_town_population_by_age') }}
order by as_of_date, row_order, case when age_group = '総数' then 0 else try_cast(regexp_extract(age_group, '^[0-9]+') as integer) + 1 end
