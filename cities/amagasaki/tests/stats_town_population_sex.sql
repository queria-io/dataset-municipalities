{# 町丁別の世帯数と人口で、男 + 女が人口（男女計）と一致すること（どれかが NULL の町丁は比べない）。
   全市・地区の合計の行は、どの列も NULL にならないこと。
   列の取り違えや、行の読み違えがあると落ちる。 #}

select as_of_date, row_order, row_type, street_address, household_total, population_total, population_male, population_female
from {{ ref('stats_town_population') }}
where population_male + population_female <> population_total
    or (
        row_type <> '町丁'
        and (household_total is null or population_total is null or population_male is null or population_female is null)
    )
