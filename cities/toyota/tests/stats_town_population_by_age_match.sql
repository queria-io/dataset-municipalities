{# 町丁字別の年齢別人口の総数の行が、町丁字別の世帯数と人口（town_population）の、同じ時点・行の区分・町丁字の人口と一致すること（男女計・男・女）。
   人口の表の町丁字は、丁目・字・町名のみの行と、それらを持たない町の行（次の行が丁目・字・町名のみの行でない町の行）。
   年齢別人口にだけある町丁字も、人口の表にしかない町丁字も許さない。row_order が人口の表の順と同じであることも確かめる。
   町丁字の人口の取り違えや、1 人の違いでも落ちる。 #}

with ordered as (
    select
        *,
        lead(row_type) over (partition by as_of_date order by row_order) as next_type
    from {{ ref('stats_town_population') }}
),

town as (
    select
        as_of_date,
        row_type,
        street_address,
        population_total,
        population_male,
        population_female,
        row_number() over (partition by as_of_date order by row_order) as leaf_order
    from ordered
    where row_type in ('丁目', '字', '町名のみ')
        or (row_type = '町' and coalesce(next_type, '町') in ('町', '地区', '市'))
),

age as (
    select as_of_date, row_order, row_type, street_address, population_total, population_male, population_female
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
)

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    a.row_order,
    t.leaf_order,
    coalesce(a.row_type, t.row_type) as row_type,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total as age_total,
    t.population_total as town_total
from age as a
full outer join town as t
    on t.as_of_date = a.as_of_date
    and t.row_type = a.row_type
    and t.street_address = a.street_address
where a.row_order is null
    or t.leaf_order is null
    or a.row_order <> t.leaf_order
    or a.population_total <> t.population_total
    or a.population_male <> t.population_male
    or a.population_female <> t.population_female
