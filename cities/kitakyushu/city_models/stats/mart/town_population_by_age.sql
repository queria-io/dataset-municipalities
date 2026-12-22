-- 北九州市の町丁別・年齢別の人口（住民基本台帳。1行 = 時点 × 区の合計または町丁 × 年齢階級）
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
    source_url
from {{ ref('stg_town_population_by_age') }}
order by as_of_date, row_order, case age_group when '総数' then 0 when '年齢不詳' then 2 else 1 end, age_from
