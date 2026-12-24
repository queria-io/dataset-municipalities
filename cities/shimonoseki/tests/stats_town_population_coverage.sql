{# 町丁別の世帯数と人口が、各年の 1 月 1 日に最も近い時点（2015 年から。183 日以内）と最新の時点にあり、
   どの時点も市の行が 1 行と町丁の行があること。2020 年だけは 2019-12-31 の表が全市の表と合わないので、次に近い
   2020-01-31 を使う。ほかの時点が混ざっても落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = '町丁') as towns
    from {{ ref('stats_town_population') }}
    group by as_of_date
),

expected as (
    select case year when 2015 then date '2015-01-31' when 2020 then date '2020-01-31' else make_date(year - 1, 12, 31) end as as_of_date
    from range(2015, (select year(max(as_of_date)) + 1 from by_date)) as r(year)
)

select as_of_date, 'missing' as problem
from expected
where as_of_date not in (select as_of_date from by_date)

union all

select as_of_date, 'unexpected'
from by_date
where as_of_date not in (select as_of_date from expected)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, 'rows'
from by_date
where cities <> 1 or towns < 500
