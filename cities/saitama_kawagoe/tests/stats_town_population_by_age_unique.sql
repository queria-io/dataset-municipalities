{# 町丁別の年齢別人口の行が、時点・行の順番（row_order）・年齢の区分で一意であり、町丁の名前も時点ごとに一意であること。
   2013-01-01 と 2014-01-01 の原典は、大字下松原が 2 つ、大字的場が 3 つのまとまりに分かれている。 #}

select as_of_date, row_order, age_group as name, count(*) as n
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_order, age_group
having count(*) > 1

union all

select as_of_date, null, street_address, count(*)
from {{ ref('stats_town_population_by_age') }}
where age_group = '総数'
group by as_of_date, street_address
having count(*) <> (
    case
        when as_of_date in (date '2013-01-01', date '2014-01-01') and street_address = '大字下松原' then 2
        when as_of_date in (date '2013-01-01', date '2014-01-01') and street_address = '大字的場' then 3
        else 1
    end
)
