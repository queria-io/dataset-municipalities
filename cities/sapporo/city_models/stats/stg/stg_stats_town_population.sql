{# 町名・条丁目別の世帯数と人口のステージング。時点を DATE に、世帯数・人口を INTEGER に型変換し、
   行の階層（0 市の合計 / 1 区の合計 / 2 区の小計 / 3 町の小計 / 4 町丁目）を行の区分の名前にする。
   区の小計は北区と南区の出張所別の行（2012年7月まで）で、街の名前の列に出張所の範囲の注記を持つ。
   町の小計は条丁目の行の和（「大通東」「南東」）。市と区の合計の行は町丁目の名前が NULL。 #}

select
    cast(as_of_date as date) as as_of_date,
    row_order,
    city_code,
    city_and_county,
    case area_level
        when '0' then '市'
        when '1' then '区'
        when '2' then '区小計'
        when '3' then '町小計'
        when '4' then '町丁目'
    end as row_type,
    nullif(street_address, '') as street_address,
    {{ stats_integer('household_total') }} as household_total,
    {{ stats_integer('population_total') }} as population_total,
    {{ stats_integer('population_male') }} as population_male,
    {{ stats_integer('population_female') }} as population_female,
    source_url
from {{ ref('raw_stats_town_population') }}
