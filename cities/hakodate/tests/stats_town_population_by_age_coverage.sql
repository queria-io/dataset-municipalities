{# 町丁別の年齢別人口が、各年の 1 月 1 日に最も近い時点（2002 年から。183 日以内）と最新の時点にあり、
   どの時点も市の行が 1 行、支所（本庁を含む）の行が 2004 年 12 月の合併の前は 4 行、後は 8 行そろっていること。
   時点のファイルの取り違えや、シートの読み落としで支所や時点が減ると落ちる。
   1 月 1 日に最も近い時点でも最新の時点でもない時点が混ざっても落ちる。
   最新の時点だけが欠けたときは、世帯数と人口との照合（stats_town_population_by_age_match）で落ちる。 #}

with by_date as (
    select
        as_of_date,
        count(*) filter (where row_type = '市') as cities,
        count(*) filter (where row_type = '支所') as branches
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
    group by as_of_date
),

januaries as (
    select unnest(generate_series(date '2002-01-01', (select max(as_of_date) from by_date) + interval 183 day, interval 1 year))::date as january
),

nearest as (
    select j.january, (
        select b.as_of_date from by_date as b
        order by abs(date_diff('day', j.january, b.as_of_date)), b.as_of_date
        limit 1
    ) as as_of_date
    from januaries as j
)

select january as as_of_date, null as cities, null as branches
from nearest
where as_of_date is null or abs(date_diff('day', january, as_of_date)) > 183

union all

select as_of_date, cities, branches
from by_date
where as_of_date not in (select as_of_date from nearest)
    and as_of_date <> (select max(as_of_date) from by_date)

union all

select as_of_date, cities, branches
from by_date
where cities <> 1 or branches <> case when as_of_date < date '2004-12-01' then 4 else 8 end

union all

select d as as_of_date, null, null
from (values (date '2015-12-31'), (date '2020-12-31')) as v(d)
where d not in (select as_of_date from by_date)
