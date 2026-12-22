{# 町丁別の世帯数と人口で、どの行も世帯数と人口（総数・男・女）が欠けず、人口の総数が男と女の和に一致すること。
   原典の CSV は、秘匿や空欄の行を持たない（取り込みの中でも、数字として読めない行は止める）。
   区の合計の行は原典に無いので、町丁の和と区の合計の照合は by_age_ward_total の検査で行う。 #}

select as_of_date, row_order, city_and_county, street_address,
    household_total, population_total, population_male, population_female
from {{ ref('town_population') }}
where household_total is null
    or population_total is null
    or population_male is null
    or population_female is null
    or street_address is null
    or population_total <> population_male + population_female
    or household_total < 0
    or population_total < 0
