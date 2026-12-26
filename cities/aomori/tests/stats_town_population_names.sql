{# 町丁別の世帯数と人口の町丁の名前が、前後の時点と対応すること。原典は住民がいなくなった住所の行を持たないので、
   人口が 10 人以下の住所の出入りは見ない。次のどれかで落ちる。
   - 前後の時点にある名前がその時点だけ無い（町丁の行の欠落、1 つの時点だけの名前の取り違え）
   - 前の時点にある名前が無くなり、同じ時点に新しい名前が 1 つも無い（町丁の行の欠落。町名の変更では新しい名前が増える）
   - 名前が空・空白や制御文字・私用領域の文字を含む
   2007-12-31 の「浪岡大字郷山前字山井」（直前の時点で 16 人）は、原典に行が無い。 #}

with towns as (
    select distinct as_of_date, street_address, population_total as population
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
),

dates as (
    select
        as_of_date,
        lag(as_of_date) over (order by as_of_date) as previous_date,
        lead(as_of_date) over (order by as_of_date) as next_date
    from (select distinct as_of_date from towns)
),

removed as (
    select d.as_of_date, p.street_address
    from dates as d
    inner join towns as p on p.as_of_date = d.previous_date
    where p.population > 10
        and not (d.as_of_date = date '2007-12-31' and p.street_address = '浪岡大字郷山前字山井')
        and not exists (
            select 1 from towns as t where t.as_of_date = d.as_of_date and t.street_address = p.street_address
        )
),

added as (
    select d.as_of_date, t.street_address
    from dates as d
    inner join towns as t on t.as_of_date = d.as_of_date
    where d.previous_date is not null
        and not exists (
            select 1 from towns as p where p.as_of_date = d.previous_date and p.street_address = t.street_address
        )
),

missing_only_here as (
    select d.as_of_date, r.street_address
    from dates as d
    inner join removed as r on r.as_of_date = d.as_of_date
    inner join towns as n on n.as_of_date = d.next_date and n.street_address = r.street_address
)

select as_of_date, street_address, 'この時点だけ無い名前' as problem
from missing_only_here

union all

select as_of_date, street_address, '無くなった名前' as problem
from removed
where as_of_date not in (select as_of_date from added)

union all

select as_of_date, street_address, '読めない名前' as problem
from {{ ref('stats_town_population') }}
where row_type = '町丁'
    and (street_address is null or regexp_matches(street_address, '[\s\p{Cc}\p{Cf}\p{Co}]'))
