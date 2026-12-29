{# 福岡市の公称町別の世帯数と人口が、1996〜2000年の9月末と、2001年4月から2023年12月まで毎月末と、2024年以降は毎年9月末にそろい、
   どの時点も 7 区（東区 40131 から早良区 40137）の公称町の行があること。区の合計の行は、ある時点では 7 区そろうか 1 行も無いかのどちらか。
   年齢別の表は、1996年から毎年9月末にそろい、どの時点も 7 区の行があること。
   Excel の読み落としや、CSV の取り違えで時点や区が減ると落ちる。 #}

with expected as (
    select 'town_population' as table_name, last_day(date '2001-04-01' + to_months(m)) as as_of_date
    from range(0, 12 * 22 + 9) as t(m)
    union all
    select 'town_population', make_date(y, 9, 30)
    from range(1996, 2001) as t(y)
    union all
    select 'town_population', make_date(y, 9, 30)
    from range(2024, (select max(year) from {{ ref('stats_town_population') }}) + 1) as t(y)
    union all
    select 'town_population_by_age', make_date(y, 9, 30)
    from range(1996, (select max(year) from {{ ref('town_population_by_age') }}) + 1) as t(y)
),

actual as (
    select
        'town_population' as table_name,
        as_of_date,
        count(distinct city_code) filter (where row_type = '町丁') as towns_wards,
        count(*) filter (where row_type = '区') as ward_rows
    from {{ ref('stats_town_population') }}
    group by as_of_date
    union all
    select
        'town_population_by_age',
        as_of_date,
        count(distinct city_code),
        0
    from {{ ref('town_population_by_age') }}
    group by as_of_date
)

select e.table_name, e.as_of_date, a.towns_wards, a.ward_rows
from expected as e
left join actual as a on a.table_name = e.table_name and a.as_of_date = e.as_of_date
where a.as_of_date is null or a.towns_wards <> 7 or a.ward_rows not in (0, 7)
