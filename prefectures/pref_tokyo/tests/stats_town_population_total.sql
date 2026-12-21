{# 町丁別の世帯数と人口で、区市町村ごとに総数の行がちょうど 1 行あり、町丁の人口の和が総数の行と一致すること。
   区市町村の決め直し（stg_town_population）を誤ると、町丁が別の区市町村に入って和がずれる。
   2001年分の大田区は原典で町丁の和が総数より 1 人少ないので除く。 #}

with by_city as (
    select
        year,
        city_code,
        count(*) filter (where row_type <> '町丁') as total_rows,
        count(*) filter (where row_type = '町丁') as town_rows,
        sum(population_total) filter (where row_type <> '町丁') as total,
        sum(population_total) filter (where row_type = '町丁') as town_sum
    from {{ ref('town_population') }}
    group by year, city_code
)

select *
from by_city
where total_rows <> 1
    or (town_rows > 0 and total <> town_sum and not (year = 2001 and city_code = '13111'))
