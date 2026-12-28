{# 1行 = 年 × 7分位階層 × 項目であること、各年に区分（都平均と第1〜第7階層）がそろい、
   区分ごとの項目の数が同じこと、世帯数分布の7階層の合計が10000（丸めで±5）、
   消費支出が大分類の和と丸めの範囲（差5まで）で一致すること、
   都平均の値が household_budget（長期時系列表1）の同じ年・項目の値と一致することを確かめる。 #}

with by_key as (
    select year, income_septile, item, count(*) as row_count
    from {{ ref('household_budget_by_income_septile') }}
    group by all
),

by_class as (
    select year, income_septile, count(*) as item_count
    from by_key
    group by all
),

by_year as (
    select year, count(distinct income_septile) as class_count, count(distinct item_count) as item_count_kinds
    from by_class
    group by year
),

households as (
    select year, sum(value) as total
    from {{ ref('household_budget_by_income_septile') }}
    where item = '世帯数分布' and income_septile <> '都平均'
    group by year
),

expenditure as (
    select
        e.year,
        e.income_septile,
        e.value as reported,
        sum(d.value) as computed
    from {{ ref('household_budget_by_income_septile') }} as e
    inner join {{ ref('household_budget_by_income_septile') }} as d
        on e.year = d.year
        and e.income_septile = d.income_septile
        and regexp_matches(d.item, '^生計支出／消費支出／[^／]+$')
    where e.item = '生計支出／消費支出'
    group by all
),

against_long_series as (
    select i.year, i.item
    from {{ ref('household_budget_by_income_septile') }} as i
    inner join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    where i.income_septile = '都平均' and abs(i.value - h.value) > 0.5
),

matched_years as (
    select y.year, count(h.item) as matched
    from (select distinct year from {{ ref('household_budget_by_income_septile') }}) as y
    left join {{ ref('household_budget_by_income_septile') }} as i
        on y.year = i.year and i.income_septile = '都平均'
    left join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    group by y.year
)

select year, item, 'duplicate' as check_name
from by_key
where row_count > 1
union all
select year, null, 'class count is not 8' as check_name
from by_year
where class_count <> 8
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
