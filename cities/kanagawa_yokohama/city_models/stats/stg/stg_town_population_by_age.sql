{# 町丁別の年齢階級別人口のステージング。集計時点を DATE に型変換する。年は集計時点の年。
   原典は男女別の人口だけなので、人口は男と女の和（どちらかが秘匿のときは NULL）。 #}

select
    year(cast(as_of_date as date)) as year,
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    row_type,
    nullif(street_address, '') as street_address,
    age_group,
    age_from,
    age_to,
    population_male + population_female as population_total,
    population_male,
    population_female,
    source_url
from {{ ref('raw_town_population_by_age') }}
