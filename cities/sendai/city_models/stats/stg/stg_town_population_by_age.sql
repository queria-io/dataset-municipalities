{# 町丁目別の年齢階級別人口のステージング。集計時点を DATE に型変換する。年は集計時点の年。
   原典が秘匿する町丁目の行は、階級のすべてが NULL（2010年以降は総数に値があり、2009年まではその行の総数も NULL）。 #}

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
    population_total,
    population_male,
    population_female,
    source_url
from {{ ref('raw_town_population_by_age') }}
