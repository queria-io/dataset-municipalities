{# 1行 = 年 × 7分位階層 × 項目であること、各年に区分（都平均と第1〜第7階層）がそろい、
   区分ごとの項目の数が同じこと、世帯数分布の7階層の合計が10000（丸めで±5）、
   生計支出が階層の順に増えること、消費支出が大分類の和と丸めの範囲（差5まで）で一致すること、
   都平均の値が household_budget（長期時系列表1）の同じ年・項目の値と一致することを確かめる。
   sum や結合が空になって素通りしないよう、値が無いときも失敗にする。 #}

with septile as (
    select * from {{ ref('household_budget_by_expenditure_septile') }}
),

by_class as (
    select
        year,
        expenditure_septile,
        count(*) as row_count,
        count(distinct item) as item_count,
        max(value) filter (where item = '世帯数分布') as households,
        max(value) filter (where item = '生計支出') as living_expenditure,
        max(value) filter (where item = '生計支出／消費支出') as consumption,
        sum(value) filter (where regexp_matches(item, '^生計支出／消費支出／[^／]+$')) as categories
    from septile
    group by year, expenditure_septile
),

by_year as (
    select
        year,
        count(*) filter (
            where expenditure_septile in (
                '都平均', '第1階層', '第2階層', '第3階層', '第4階層', '第5階層', '第6階層', '第7階層'
            )
        ) as known_classes,
        count(*) as class_count,
        count(distinct item_count) as item_count_kinds,
        sum(households) filter (where expenditure_septile <> '都平均') as households
    from by_class
    group by year
),

ordered as (
    select
        year,
        expenditure_septile,
        living_expenditure,
        lag(living_expenditure) over (partition by year order by expenditure_septile) as lower_expenditure
    from by_class
    where expenditure_septile <> '都平均'
),

against_long_series as (
    select
        s.year,
        count(h.item) as matched,
        count(*) filter (where h.item is not null and s.value is distinct from h.value) as different
    from septile as s
    left join {{ ref('household_budget') }} as h
        on s.year = h.year and s.item = h.item
    where s.expenditure_septile = '都平均'
    group by s.year
)

select year, expenditure_septile, 'duplicate item' as check_name
from by_class
where row_count <> item_count
union all
select year, null, 'classes are not the average and septiles 1 to 7'
from by_year
where known_classes <> 8 or class_count <> 8
union all
select year, null, 'item count differs between classes'
from by_year
where item_count_kinds <> 1
union all
select year, null, 'household distribution does not total 10000'
from by_year
where households is null or abs(households - 10000) > 5
union all
select year, expenditure_septile, 'living expenditure does not increase with septile'
from ordered
where living_expenditure is null or living_expenditure <= lower_expenditure
union all
select year, expenditure_septile, 'consumption is not the sum of categories'
from by_class
where consumption is null or categories is null or abs(consumption - categories) > 5
union all
select year, null, 'average differs from household_budget'
from against_long_series
where matched < 30 or different > 0
