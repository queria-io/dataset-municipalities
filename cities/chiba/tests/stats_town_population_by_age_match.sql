{# 町丁別の年齢別人口の総数の行が、町丁別の世帯数と人口（town_population）と同じ時点にあるとき、町丁ごとに
   人口（男女計・男・女）と一致すること。区の合計の行も、人口の表の区の合計の行と一致する。
   2 つの表は別の資料で、時点が同じなら総数は同じ。
   年齢別人口は 2016 年 12 月末までは人口 0 の町丁の行を持たないので、人口の表にだけある町丁は、人口が 0 のときだけ許す。
   年齢別人口にだけある町丁は許さない（町丁の読み落とし）。
   花見川区の「花見川」は、年齢別では 1〜9 が別の行（花見川1〜花見川9）、人口の表では 2018 年から「花見川(1)」〜「花見川(9)」、
   2017 年 12 月末は 1 行の「花見川」なので、「花見川」にまとめて比べる。
   原典の食い違いは、1994 年 3 月末の美浜区の中瀬1丁目（人口の表は 1 人、年齢別は 0 人）と中瀬2丁目（人口の表は 0 人、年齢別は 1 人。
   男）だけで、その 2 つを合わせて比べる。 #}

with age as (
    select
        as_of_date,
        city_code,
        row_type,
        case
            when city_code = '12102' and regexp_matches(street_address, '^花見川([0-9]|\([0-9]\))?$') then '花見川'
            when as_of_date = date '1994-03-31' and city_code = '12106' and street_address in ('中瀬1丁目', '中瀬2丁目') then '中瀬1・2丁目'
            else street_address
        end as street_address,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
        and as_of_date in (select as_of_date from {{ ref('stats_town_population') }})
    group by all
),

town as (
    select
        as_of_date,
        city_code,
        row_type,
        case
            when city_code = '12102' and regexp_matches(street_address, '^花見川([0-9]|\([0-9]\))?$') then '花見川'
            when as_of_date = date '1994-03-31' and city_code = '12106' and street_address in ('中瀬1丁目', '中瀬2丁目') then '中瀬1・2丁目'
            else street_address
        end as street_address,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('stats_town_population') }}
    where as_of_date in (select as_of_date from {{ ref('town_population_by_age') }})
    group by all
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
from age as a
full outer join town as t
    on t.as_of_date = a.as_of_date
    and t.city_code = a.city_code
    and t.row_type = a.row_type
    and t.street_address is not distinct from a.street_address
where (a.city_code is null and t.population_total is distinct from 0)
    or t.city_code is null
    or (
        a.city_code is not null
        and t.city_code is not null
        and (
            a.population_total is distinct from t.population_total
            or a.population_male is distinct from t.population_male
            or a.population_female is distinct from t.population_female
        )
    )
