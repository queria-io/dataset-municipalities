{# 町丁別の世帯数と人口で、区ごとに町丁目の行の和が区の合計の行と、区の合計の行の和が市の行と一致すること
   （世帯数・人口・男・女のそれぞれ）。町丁目の行は row_type = '町丁目'（大字計の行。小字の行 '字' は含まない）。
   秘匿された町丁目は人口が NULL で、合算先の町丁目に人数が含まれるので、NULL を除いた和が一致する。世帯数は秘匿されない。
   例外は 2009-04-01 の宮城野区の世帯数（原典で区の合計が町丁目の和より 1 多い）だけで、その差を 1 に固定する。
   町丁目の行を 1 つ落とすと、その町丁目の世帯数が 1 以上なので、どの時点でもこの検査が落ちる。 #}

with ward as (
    select
        as_of_date,
        city_code,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(household_total) filter (where row_type = '町丁目') as town_household,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_total) filter (where row_type = '町丁目') as town_population,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_male) filter (where row_type = '町丁目') as town_male,
        sum(population_female) filter (where row_type = '区') as ward_female,
        sum(population_female) filter (where row_type = '町丁目') as town_female,
        count(*) filter (where row_type = '区') as ward_rows
    from {{ ref('stats_town_population') }}
    where row_type in ('区', '町丁目')
    group by as_of_date, city_code
),

city as (
    select
        as_of_date,
        sum(household_total) filter (where row_type = '市') as city_household,
        sum(household_total) filter (where row_type = '区') as ward_household,
        sum(population_total) filter (where row_type = '市') as city_population,
        sum(population_total) filter (where row_type = '区') as ward_population,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '区') as ward_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '区') as ward_female
    from {{ ref('stats_town_population') }}
    group by as_of_date
)

select as_of_date, city_code, 'ward' as level
from ward
where ward_rows <> 1
    or ward_household - town_household is distinct from case when as_of_date = date '2009-04-01' and city_code = '04102' then 1 else 0 end
    or ward_population is distinct from town_population
    or ward_male is distinct from town_male
    or ward_female is distinct from town_female

union all

select as_of_date, null, 'city'
from city
where city_household is distinct from ward_household
    or city_population is distinct from ward_population
    or city_male is distinct from ward_male
    or city_female is distinct from ward_female
