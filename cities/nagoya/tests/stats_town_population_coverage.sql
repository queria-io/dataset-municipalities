{# 町丁別の世帯数と人口が 2006 年から毎年あり、どの年も区の合計の行が 16 区そろっていること。
   年の Excel の取り違えや、シートの読み落としで区が減ると落ちる。 #}

with by_year as (
    select year, count(*) filter (where row_type = '区') as wards
    from {{ ref('stats_town_population') }}
    group by year
),

years as (
    select unnest(range(2006, (select max(year) from by_year) + 1)) as year
)

select y.year, b.wards
from years as y
left join by_year as b on b.year = y.year
where b.wards is null or b.wards <> 16
