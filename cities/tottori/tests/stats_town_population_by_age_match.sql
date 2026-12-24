{# 町丁別の年齢別人口の総数の行と、町丁別の世帯数と人口の行が、両方にある時点で、行の区分・名前ごとに対応し、
   人口・男・女が一致すること。合算した行（「A・B」）は、町丁別の世帯数と人口の A と B の和と一致すること。
   どちらかの表の行の欠落、値の読み違い、時点のファイルの取り違えで落ちる。
   年齢別の時点で町丁別の世帯数と人口に無いのは、四半期の時点（2001-03-31 と最新の四半期末）だけであること。 #}

with by_age as (
    select * from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
),

town as (
    select * from {{ ref('stats_town_population') }}
),

-- 合算した行に含まれる町（「福部町久志羅・中」は福部町久志羅と福部町中）
members as (
    select as_of_date, street_address as merged, parts[1] as town
    from (select *, string_split(street_address, '・') as parts from by_age where street_address like '%・%')

    union all

    select as_of_date, street_address, regexp_extract(parts[1], '^.+?町') || part
    from (select *, string_split(street_address, '・') as parts from by_age where street_address like '%・%'),
        unnest(parts[2:]) as u(part)
),

expected as (
    select
        t.as_of_date, t.row_type, coalesce(m.merged, t.street_address) as street_address,
        sum(t.population_total) as total, sum(t.population_male) as male, sum(t.population_female) as female
    from town as t
    left join members as m on m.as_of_date = t.as_of_date and m.town = t.street_address
    where t.as_of_date in (select as_of_date from by_age)
    group by t.as_of_date, t.row_type, coalesce(m.merged, t.street_address)
),

actual as (
    select * from by_age
    where as_of_date in (select as_of_date from town)
)

select
    coalesce(a.as_of_date, e.as_of_date) as as_of_date,
    coalesce(a.street_address, e.street_address) as street_address,
    a.population_total,
    e.total as town_total
from actual as a
full join expected as e
    on e.as_of_date = a.as_of_date and e.row_type = a.row_type and e.street_address is not distinct from a.street_address
where a.population_total is distinct from e.total
    or a.population_male is distinct from e.male
    or a.population_female is distinct from e.female

union all

select as_of_date, null, null, null
from by_age
where row_type = '市'
    and as_of_date not in (select as_of_date from town)
    and as_of_date <> date '2001-03-31'
    and as_of_date <> (select max(as_of_date) from by_age)
