{# 丁目の行（町丁目の下の行。「根岸町未表示」のような未表示の行を含む）の和が、親の町丁目の行と一致すること
   （世帯数・人口・男・女）。親は row_order で直前にある町丁目の行。親と丁目の行にすべて値がある町丁目だけを検査する
   （原典が秘匿する行は値が NULL）。差があるのは、次の 2 件（世帯数・人口とも、親が丁目の行の和より 1 多い）だけで、
   それ以外は全時点で一致している。男・女の差は、どの町丁目も 0 以上であること。
   2026年11月末までの 29 時点で、親に丁目の行がある 3,306 件のうち、検査できるのは 2,952 件（残りは親か丁目の行が秘匿）。 #}

with rows as (
    select
        *,
        sum(case when row_type = '町丁目' then 1 else 0 end) over (partition by as_of_date order by row_order) as parent_no
    from {{ ref('stats_town_population') }}
    where row_type in ('町丁目', '丁目')
),

by_parent as (
    select
        as_of_date,
        parent_no,
        max(city_code) filter (where row_type = '町丁目') as city_code,
        max(street_address) filter (where row_type = '町丁目') as parent,
        max(household_total) filter (where row_type = '町丁目') as parent_household,
        max(population_total) filter (where row_type = '町丁目') as parent_population,
        max(population_male) filter (where row_type = '町丁目') as parent_male,
        max(population_female) filter (where row_type = '町丁目') as parent_female,
        sum(household_total) filter (where row_type = '丁目') as sub_household,
        sum(population_total) filter (where row_type = '丁目') as sub_population,
        sum(population_male) filter (where row_type = '丁目') as sub_male,
        sum(population_female) filter (where row_type = '丁目') as sub_female,
        count(*) filter (where row_type = '丁目') as subs,
        count(population_total) filter (where row_type = '丁目') as subs_filled
    from rows
    group by as_of_date, parent_no
),

known(as_of_date, city_code, parent, household_gap, population_gap) as (
    values
        (date '1998-12-31', '14104', '翁町', 1, 1),
        (date '1999-12-31', '14104', '翁町', 1, 1)
)

select
    b.as_of_date,
    b.city_code,
    b.parent,
    b.parent_household - b.sub_household as household_gap,
    b.parent_population - b.sub_population as population_gap,
    k.household_gap as expected_household_gap,
    k.population_gap as expected_population_gap
from by_parent as b
left join known as k on k.as_of_date = b.as_of_date and k.city_code = b.city_code and k.parent = b.parent
where b.subs > 0
    and b.subs_filled = b.subs
    and b.parent_population is not null
    and (
        b.parent_household - b.sub_household is distinct from coalesce(k.household_gap, 0)
        or b.parent_population - b.sub_population is distinct from coalesce(k.population_gap, 0)
        or b.parent_male < b.sub_male
        or b.parent_female < b.sub_female
    )
