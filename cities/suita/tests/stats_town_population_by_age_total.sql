{# 町丁別の年齢別人口で、時点ごとに市内全域の行（row_type = '市'）がちょうど 1 行あり、年齢階級ごとに、町丁の行の和が市内全域の行と一致すること。
   総数は、年齢階級が NULL（秘匿）でない町丁の行の和が市内全域の行と一致する。年齢が秘匿された町丁の総数は、近隣の町丁の総数に含まれているので、
   足すと二重になる。町丁の読み落としや、階級の取り違えで和がずれると落ちる。 #}

with towns as (
    select
        t.as_of_date,
        t.age_group,
        sum(t.population_total) filter (where hidden.row_order is null) as population_total
    from {{ ref('stats_town_population_by_age') }} as t
    left join (
        select as_of_date, row_order
        from {{ ref('stats_town_population_by_age') }}
        where row_type = '町丁' and age_group <> '総数'
        group by as_of_date, row_order
        having count(population_total) = 0
    ) as hidden
        on hidden.as_of_date = t.as_of_date and hidden.row_order = t.row_order
    where t.row_type = '町丁'
    group by t.as_of_date, t.age_group
),

city as (
    select as_of_date, age_group, population_total, count(*) over (partition by as_of_date, age_group) as n
    from {{ ref('stats_town_population_by_age') }}
    where row_type = '市'
)

select coalesce(c.as_of_date, t.as_of_date) as as_of_date, coalesce(c.age_group, t.age_group) as age_group, c.population_total as city_total, t.population_total as town_total
from city as c
full outer join towns as t
    on t.as_of_date = c.as_of_date and t.age_group = c.age_group
where c.n is distinct from 1
    or t.age_group is null
    or c.population_total is distinct from t.population_total
