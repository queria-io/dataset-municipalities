{# 学区別、町丁目別の世帯数と人口のステージング。世帯数・人口を INTEGER に型変換し（原典の '-' と空欄は NULL）、
   行の階層（0 区の合計 / 1 学区の合計 / 2 町丁目 / 3 町丁目の下の丁目・字）を行の区分の名前にする。
   学区の名前は学区の行と、その学区に属する町丁目の行が持ち、区の合計の行は NULL。
   町丁目の名前は町丁目の行と丁目・字の行が持つ（丁目・字の行は親の町丁目の名前に子の名前をつなげた値）。 #}

select
    cast(year as integer) as year,
    row_order,
    city_code,
    city_and_county,
    case area_level
        when '0' then '区'
        when '1' then '学区'
        when '2' then '町丁目'
        when '3' then '丁目・字'
    end as row_type,
    nullif(school_district, '') as school_district,
    nullif(street_address, '') as street_address,
    {{ stats_integer('household_total') }} as household_total,
    {{ stats_integer('population_total') }} as population_total,
    {{ stats_integer('population_male') }} as population_male,
    {{ stats_integer('population_female') }} as population_female,
    source_url
from {{ ref('raw_stats_town_population') }}
