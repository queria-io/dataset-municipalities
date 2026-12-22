{# 町丁字別の世帯数と人口で、地区ごとの町・丁目・字・町名のみの行数（全市・地区の行を除く）が、前の時点より減らないこと。
   原典は人口が 0 の町丁字の行も持つので、行数は町名の変更と統合でしか変わらない。
   町丁字の行が抜けても、人口が 0 の町丁字は合計との差が変わらないので、行数でも確かめる。 #}

with ordered as (
    select
        *,
        last_value(case when row_type = '地区' then street_address end ignore nulls)
            over (partition by as_of_date order by row_order rows between unbounded preceding and current row) as district
    from {{ ref('stats_town_population') }}
),

counts as (
    select as_of_date, district, count(*) as towns
    from ordered
    where row_type not in ('市', '地区')
    group by as_of_date, district
),

with_previous as (
    select
        *,
        lag(towns) over (partition by district order by as_of_date) as previous_towns
    from counts
)

select as_of_date, district, towns, previous_towns
from with_previous
where towns < previous_towns
