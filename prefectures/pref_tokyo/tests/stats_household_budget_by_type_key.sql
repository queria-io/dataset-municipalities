{# 1行 = 年 × 世帯類型 × 項目であること、各年に世帯類型（都平均と各区分。2011年までは5、2012年からは7）がそろい、
   世帯類型ごとの項目の数が同じこと、世帯数分布が互いに排他の区分
   （2011年までは4区分、2012年からは再掲の夫婦共働き世帯と一人親の内訳を除く4区分）で合計10000（丸めで±5）、
   消費支出が大分類の和と丸めの範囲（差5まで）で一致すること、
   都平均の値が household_budget（長期時系列表1）の同じ年・項目の値と一致することを確かめる。 #}

with by_key as (
    select year, household_type, item, count(*) as row_count
    from {{ ref('household_budget_by_type') }}
    group by all
),

by_class as (
    select year, household_type, count(*) as item_count
    from by_key
    group by all
),

by_year as (
    select year, count(distinct household_type) as class_count, count(distinct item_count) as item_count_kinds
    from by_class
    group by year
),

households as (
    select year, sum(value) as total
    from {{ ref('household_budget_by_type') }}
    where item = '世帯数分布'
        and household_type not in ('都平均', '（再掲）夫婦共働き世帯')
        and household_type not like '%／%'
    group by year
),

expenditure as (
    select
        e.year,
        e.household_type,
        e.value as reported,
        sum(d.value) as computed
    from {{ ref('household_budget_by_type') }} as e
    inner join {{ ref('household_budget_by_type') }} as d
        on e.year = d.year
        and e.household_type = d.household_type
        and regexp_matches(d.item, '^生計支出／消費支出／[^／]+$')
    where e.item = '生計支出／消費支出'
    group by all
),

against_long_series as (
    select i.year, i.item
    from {{ ref('household_budget_by_type') }} as i
    inner join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    where i.household_type = '都平均' and abs(i.value - h.value) > 0.5
),

matched_years as (
    select y.year, count(h.item) as matched
    from (select distinct year from {{ ref('household_budget_by_type') }}) as y
    left join {{ ref('household_budget_by_type') }} as i
        on y.year = i.year and i.household_type = '都平均'
    left join {{ ref('household_budget') }} as h
        on i.year = h.year and i.item = h.item
    group by y.year
)

select year, item, 'duplicate' as check_name
from by_key
where row_count > 1
union all
select year, null, 'class count is not 5 (until 2011) or 7 (from 2012)' as check_name
from by_year
where class_count <> case when year <= 2011 then 5 else 7 end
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
