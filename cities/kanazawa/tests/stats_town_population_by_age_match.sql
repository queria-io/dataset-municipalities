{# 町丁別の年齢別人口の総数の行と、町丁別の世帯数と人口の行が、時点と町丁の名前ごとに対応し、男・女の人口が一致すること。
   どちらかの表の行の欠落、値の読み違い、時点のファイルの取り違えで落ちる。
   2013 年 1 月 1 日の 3 町丁は、原典の 2 つの表が食い違う（pipelines/town_population.py の KNOWN_DIFFERENCES）。 #}

with by_age as (
    select as_of_date, street_address, population_male as male, population_female as female, count(*) as n
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
    group by all
),

town as (
    select as_of_date, street_address, population_male as male, population_female as female, count(*) as n
    from {{ ref('stats_town_population') }}
    group by all
),

difference as (
    (select * from by_age except all select * from town)
    union all
    (select * from town except all select * from by_age)
)

select *
from difference
where not (as_of_date = date '2013-01-01' and street_address in ('もりの里2丁目', '太陽が丘第9工区', '高池町'))
