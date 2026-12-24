{# 町丁別の世帯数と人口で、町丁の行の和が地区の行と、地区の行の和が全市の行と合うこと
   （世帯数・人口・男・女のそれぞれ）。

   地区の中:
   - 世帯数が NULL の町丁（記載をさし控えた町丁と、原典の誤りで NULL にした町丁）が無い地区は、和がぴったり合う
   - ある地区は、世帯数と人口の町丁の和が地区の行より小さく、男と女は地区の行以下
   - 2011-10-01〜2015-10-01 の黒野地区の行は、さし控えた町丁の分を含まないので、和がぴったり合う
   全市:
   - 2011-10-01〜2015-10-01 は、地区の和が全市の行より小さい（黒野地区の行がさし控えた分を含まないため）
   - 2008-10-01 の男・女は、三輪北地区の行が NULL なので、地区の和が全市の行より小さい
   - ほかは、ぴったり合う #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

metrics as (
    select
        as_of_date,
        row_type,
        district,
        household_total is null as hidden,
        unnest(['household_total', 'population_total', 'population_male', 'population_female']) as metric,
        unnest([household_total, population_total, population_male, population_female]) as value
    from ordered
),

by_district as (
    select
        as_of_date,
        district,
        metric,
        sum(value) filter (where row_type = '地区') as parent,
        coalesce(sum(value) filter (where row_type = '町丁'), 0) as child,
        coalesce(bool_or(hidden) filter (where row_type = '町丁'), false) as hidden
    from metrics
    where row_type in ('地区', '町丁')
    group by as_of_date, district, metric
),

by_city as (
    select
        as_of_date,
        metric,
        sum(value) filter (where row_type = '市') as parent,
        sum(value) filter (where row_type = '地区') as child,
        as_of_date between date '2011-10-01' and date '2015-10-01'
            or (as_of_date = date '2008-10-01' and metric in ('population_male', 'population_female')) as partial
    from metrics
    where row_type in ('市', '地区')
    group by as_of_date, metric
)

select as_of_date, district, metric, parent, child
from by_district
where district is null
    or (
        -- 2008-10-01 の三輪北地区の男・女は NULL
        parent is null
        and not (as_of_date = date '2008-10-01' and district = '三輪北' and metric in ('population_male', 'population_female'))
    )
    or case
        when hidden and not (district = '黒野' and as_of_date between date '2011-10-01' and date '2015-10-01')
            -- 男・女は、欠けた行が 0 人のことがあるので、親と同じでもよい
            then child > parent or (child = parent and metric in ('household_total', 'population_total'))
        else child <> parent
    end

union all

select as_of_date, null, metric, parent, child
from by_city
where parent is null
    or child is null
    or case
        when partial then child > parent or (child = parent and metric in ('household_total', 'population_total'))
        else child <> parent
    end
