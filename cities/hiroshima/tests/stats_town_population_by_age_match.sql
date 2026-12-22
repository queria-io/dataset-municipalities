{# 町丁目別の年齢別人口が、町丁目別の世帯数と人口（town_population）と同じ時点にあるとき、町丁目ごとに
   1 歳ごとの人口の和（人口・男・女）が、世帯数と人口の表の人口と一致すること。2 つの表は別の資料で、時点が同じなら
   年齢別の和は人口の表の人口と同じ。どちらかの表にしか無い町丁目があっても落ちる（町丁目の読み落とし）。
   秘匿された町丁目は両方の表で NULL なので、年齢の人口に NULL がある町丁目は比べない。
   例外は 2012 年 12 月末の佐伯区と安芸区で、原典の人口の CSV が佐伯区の 10 町丁目の区名を安芸区と書いているため、
   区名で結合できない（stats_town_population_total.sql を参照）。
   2020 年 12 月末の年齢別人口は CSV の西区の町丁目名が 1 行ずれているので Excel を読み、この検査で一致する。 #}

with age as (
    select
        as_of_date,
        city_code,
        street_address,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female,
        count(*) filter (where population_total is null or population_male is null or population_female is null) as nulls
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, street_address
),

town as (
    select as_of_date, city_code, street_address, population_total, population_male, population_female
    from {{ ref('town_population') }}
    where row_type = '町丁目'
        and as_of_date in (select as_of_date from {{ ref('town_population_by_age') }})
),

shared_age as (
    select * from age where as_of_date in (select as_of_date from {{ ref('town_population') }})
)

select
    coalesce(a.as_of_date, t.as_of_date) as as_of_date,
    coalesce(a.city_code, t.city_code) as city_code,
    coalesce(a.street_address, t.street_address) as street_address,
    a.population_total as by_age_total,
    t.population_total as by_town_total,
    a.population_male as by_age_male,
    t.population_male as by_town_male,
    a.population_female as by_age_female,
    t.population_female as by_town_female
from shared_age as a
full outer join town as t
    on t.as_of_date = a.as_of_date
    and t.city_code = a.city_code
    and t.street_address = a.street_address
where not (coalesce(a.as_of_date, t.as_of_date) = date '2012-12-31' and coalesce(a.city_code, t.city_code) in ('34107', '34108'))
    and (
        a.street_address is null
        or t.street_address is null
        or (
            a.nulls = 0
            and (
                a.population_total is distinct from t.population_total
                or a.population_male is distinct from t.population_male
                or a.population_female is distinct from t.population_female
            )
        )
    )
