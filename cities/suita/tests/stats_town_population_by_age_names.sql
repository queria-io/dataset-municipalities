{# 町丁別の年齢別人口の町丁の名前について、次の 2 つを確かめる。町丁の名前の読み違いで落ちる。
   - どの時点の町丁の名前も、年齢別人口の最新の時点にある
   - 町丁別の世帯数と人口のどこかの時点にある
   2 つの表の時点は、世帯数と人口が各年の 12 月末（2013 年は 1 月末）、年齢別人口が 3 月末と最新の時点で、同じ時点がない。 #}

select distinct as_of_date, street_address, 'not in the latest by_age point' as problem
from {{ ref('stats_town_population_by_age') }}
where row_type = '町丁'
    and street_address not in (
        select street_address
        from {{ ref('stats_town_population_by_age') }}
        where row_type = '町丁'
            and as_of_date = (select max(as_of_date) from {{ ref('stats_town_population_by_age') }})
    )

union all

select distinct as_of_date, street_address, 'not in town_population' as problem
from {{ ref('stats_town_population_by_age') }}
where row_type = '町丁'
    and street_address not in (
        select street_address
        from {{ ref('stats_town_population') }}
        where row_type = '町丁'
    )
