-- 富山市の町丁別・年齢別の人口（1行 = 時点 × 市・地域・地区・町丁 × 総数または1歳ごとの年齢）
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
from {{ ref('stg_stats_town_population_by_age') }}
order by as_of_date, row_order, age_from nulls first
