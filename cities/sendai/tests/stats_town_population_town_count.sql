{# 町丁別の世帯数と人口で、区ごとの町丁目と字の行数が、前の時点の 90% を下回らないこと。
   Excel の読み落としや、シートの途中で読み取りが止まると、行数が大きく減って落ちる。
   実測の減り方は、最大で若林区の 2017-01-01 から 2018-01-01 の 314 行から 285 行（大字計の行と小字の行の統合。91%）。 #}

with counts as (
    select as_of_date, city_code, count(*) as n
    from {{ ref('stats_town_population') }}
    where row_type in ('町丁目', '字')
    group by as_of_date, city_code
),

paired as (
    select
        as_of_date,
        city_code,
        n,
        lag(n) over (partition by city_code order by as_of_date) as previous_n,
        lag(as_of_date) over (partition by city_code order by as_of_date) as previous_date
    from counts
)

select previous_date, as_of_date, city_code, previous_n, n
from paired
where n < previous_n * 0.9
