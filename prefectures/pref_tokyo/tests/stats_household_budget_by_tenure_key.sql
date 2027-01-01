{# 1行 = 年 × 住居所有形態 × 項目であること、各年に区分（都平均と住居所有形態の区分。2011年までは6、2012年からは5）がそろい、
   区分ごとの項目の数が同じこと、世帯数分布の住居所有形態の区分（都平均を除く）の合計が10000（丸めで±5）、
   消費支出が大分類の和と丸めの範囲（差5まで）で一致すること、
   都平均の値が household_budget（長期時系列表1）の同じ年・項目の値と一致することを確かめる。 #}

with by_key as (
    select year, tenure_class, item, count(*) as row_count
    from {{ ref('household_budget_by_tenure') }}
    group by all
),

by_class as (
    select year, tenure_class, count(*) as item_count
    from by_key
    group by all
),

by_year as (
    select year, count(distinct tenure_class) as class_count, count(distinct item_count) as item_count_kinds
    from by_class
    group by year
),

households as (
    select year, sum(value) as total
    from {{ ref('household_budget_by_tenure') }}
    where item = '世帯数分布' and tenure_class <> '都平均'
    group by year
),

expenditure as (
    select
        e.year,
        e.tenure_class,
        e.value as reported,
        sum(d.value) as computed
    from {{ ref('household_budget_by_tenure') }} as e
    inner join {{ ref('household_budget_by_tenure') }} as d
        on e.year = d.year
        and e.tenure_class = d.tenure_class
        and regexp_matches(d.item, '^生計支出／消費支出／[^／]+$')
    where e.item = '生計支出／消費支出'
    group by all
),

against_long_series as (
    select i.year, i.item
    from {{ ref('household_budget_by_tenure') }} as i
    inner join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    where i.tenure_class = '都平均' and abs(i.value - h.value) > 0.5
),

matched_years as (
    select y.year, count(h.item) as matched
    from (select distinct year from {{ ref('household_budget_by_tenure') }}) as y
    left join {{ ref('household_budget_by_tenure') }} as i
        on y.year = i.year and i.tenure_class = '都平均'
    left join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    group by y.year
)

select year, item, 'duplicate' as check_name
from by_key
where row_count > 1
union all
select year, null, 'class count is not 6 (until 2011) or 5 (from 2012)' as check_name
from by_year
where class_count <> case when year <= 2011 then 6 else 5 end
union all
select year, null, 'item count differs between classes' as check_name
from by_year
where item_count_kinds <> 1
union all
select year, '世帯数分布', 'household distribution does not total 10000' as check_name
from households
where abs(total - 10000) > 5
union all
select year, '生計支出／消費支出', 'expenditure is not the sum of categories' as check_name
from expenditure
where abs(reported - computed) > 5
union all
select year, item, 'mean differs from household_budget' as check_name
from against_long_series
union all
select year, null, 'no item matches household_budget' as check_name
from matched_years
where matched < 30
