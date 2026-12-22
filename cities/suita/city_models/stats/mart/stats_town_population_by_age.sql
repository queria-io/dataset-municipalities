-- 吹田市の町丁別・年齢別の人口（1行 = 時点 × 市内全域または町丁 × 総数または5歳階級）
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
from {{ ref('stg_stats_town_population_by_age') }}
order by as_of_date, row_order, age_from nulls first
