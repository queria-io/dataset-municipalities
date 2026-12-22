{# 町丁字別の年齢別人口で、男 + 女が男女計と一致すること（総数の行も 1 歳ごとの行も。どれかが NULL の行は比べない）。
   男女の列の取り違えや、行の読み違えがあると落ちる。 #}

select as_of_date, row_order, age_group, population_total, population_male, population_female
from {{ ref('stats_town_population_by_age') }}
where population_total is not null
    and population_male is not null
    and population_female is not null
    and population_male + population_female <> population_total
