{# 町丁別の世帯数と人口が 1995 年から毎年あり、どの年も区市町村の総数の行が 62 以上あること
   （1995 年は合併前の秋川市・五日市町と田無市・保谷市で 64）。
   年のページの取り違え（第5表ではない表を読む）や、行の切れ目の判定の誤りで区市町村が減ると落ちる。 #}

with by_year as (
    select year, count(*) filter (where row_type = '区市町村') as cities
    from {{ ref('town_population') }}
    group by year
),

years as (
    select unnest(range(1995, (select max(year) from by_year) + 1)) as year
)

select y.year, b.cities
from years as y
left join by_year as b on b.year = y.year
where b.cities is null or b.cities < 62
