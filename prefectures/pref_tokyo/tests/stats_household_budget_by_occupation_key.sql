{# 1行 = 年 × 職能形態 × 項目であること、各年に区分（都平均と職能形態の8区分。2019年からは勤労者世帯のうち正規の職員・従業員の再掲が加わる）がそろい、
   区分ごとの項目の数が同じこと、世帯数分布の職能形態の区分（都平均と再掲を除く）の合計が10000（丸めで±5）、
   消費支出が大分類の和と丸めの範囲（差5まで）で一致すること、
   都平均の値が household_budget（長期時系列表1）の同じ年・項目の値と一致することを確かめる。 #}

with by_key as (
    select year, occupation_class, item, count(*) as row_count
    from {{ ref('household_budget_by_occupation') }}
    group by all
),

by_class as (
    select year, occupation_class, count(*) as item_count
    from by_key
    group by all
),

by_year as (
    select year, count(distinct occupation_class) as class_count, count(distinct item_count) as item_count_kinds
    from by_class
    group by year
),

households as (
    select year, sum(value) as total
    from {{ ref('household_budget_by_occupation') }}
    where item = '世帯数分布' and occupation_class <> '都平均' and occupation_class not like '（再掲）%'
    group by year
),

expenditure as (
    select
        e.year,
        e.occupation_class,
        e.value as reported,
        sum(d.value) as computed
    from {{ ref('household_budget_by_occupation') }} as e
    inner join {{ ref('household_budget_by_occupation') }} as d
        on e.year = d.year
        and e.occupation_class = d.occupation_class
        and regexp_matches(d.item, '^生計支出／消費支出／[^／]+$')
    where e.item = '生計支出／消費支出'
    group by all
),

against_long_series as (
    select i.year, i.item
    from {{ ref('household_budget_by_occupation') }} as i
    inner join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    where i.occupation_class = '都平均' and abs(i.value - h.value) > 0.5
),

matched_years as (
    select y.year, count(h.item) as matched
    from (select distinct year from {{ ref('household_budget_by_occupation') }}) as y
    left join {{ ref('household_budget_by_occupation') }} as i
        on y.year = i.year and i.occupation_class = '都平均'
    left join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    group by y.year
)

select year, item, 'duplicate' as check_name
from by_key
where row_count > 1
union all
select year, null, 'class count is not 9 (until 2018) or 10 (from 2019)' as check_name
from by_year
where class_count <> case when year <= 2018 then 9 else 10 end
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
