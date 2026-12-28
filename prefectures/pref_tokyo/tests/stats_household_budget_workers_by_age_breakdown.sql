{# 1行 = 年 × 年齢階層 × 項目であること、各年に都平均と年齢階層（2011年まで9、2012年から8）がそろい、
   階層ごとの項目の数が同じこと、世帯数分布の年齢階層の合計が10000（丸めで±5）、
   実収入が経常収入と特別収入の和、消費支出が大分類の和、可処分所得が実収入からその他の実支出を引いた額、
   黒字が可処分所得から消費支出を引いた額とその内訳の和に、丸めの範囲（差10まで）で一致すること、
   現物総額が収入の内訳の和とも支出の内訳の和とも一致すること（値のある2006〜2017年）、
   household_budget_by_age の都平均にある項目が「実支出／」を付けた名前で全部あることを確かめる。
   sum や結合が空になって素通りしないよう、値が無いときも失敗にする。 #}

with workers as (
    select * from {{ ref('household_budget_workers_by_age') }}
),

by_class as (
    select
        year,
        age_class,
        count(*) as row_count,
        count(distinct item) as item_count,
        max(value) filter (where item = '世帯数分布') as households,
        max(value) filter (where item = '実収入') as income,
        sum(value) filter (where item in ('実収入／経常収入', '実収入／特別収入')) as income_parts,
        max(value) filter (where item = '実支出／その他の実支出') as non_consumption,
        max(value) filter (where item = '実支出／生計支出／消費支出') as consumption,
        sum(value) filter (where regexp_matches(item, '^実支出／生計支出／消費支出／[^／]+$')) as categories,
        max(value) filter (where item = '可処分所得') as disposable_income,
        max(value) filter (where item = '黒字') as surplus,
        sum(value) filter (where regexp_matches(item, '^黒字／[^／]+$')) as surplus_parts,
        max(value) filter (where item = '現物総額') as in_kind,
        sum(value) filter (where item in ('現物総額／勤め先収入', '現物総額／その他')) as in_kind_sources,
        sum(value) filter (
            where item like '現物総額／%' and item not in ('現物総額／勤め先収入', '現物総額／その他')
        ) as in_kind_uses
    from workers
    group by year, age_class
),

by_year as (
    select
        year,
        count(*) filter (where age_class = '都平均') as averages,
        count(*) filter (where age_class <> '都平均') as age_classes,
        count(distinct item_count) as item_count_kinds,
        sum(households) filter (where age_class <> '都平均') as households
    from by_class
    group by year
),

all_household_items as (
    select
        a.year,
        a.item,
        w.item as workers_item
    from {{ ref('household_budget_by_age') }} as a
    left join workers as w
        on a.year = w.year and w.age_class = '都平均'
        and w.item in (a.item, '実支出／' || a.item)
    where a.age_class = '都平均'
)

select year, age_class, 'duplicate item' as check_name
from by_class
where row_count <> item_count
union all
select year, null, 'unexpected age classes'
from by_year
where averages <> 1 or age_classes <> case when year <= 2011 then 9 else 8 end
union all
select year, null, 'item count differs between classes'
from by_year
where item_count_kinds <> 1
union all
select year, null, 'household distribution does not total 10000'
from by_year
where households is null or abs(households - 10000) > 5
union all
select year, age_class, 'income is not the sum of its parts'
from by_class
where income is null or income_parts is null or abs(income - income_parts) > 10
union all
select year, age_class, 'consumption is not the sum of categories'
from by_class
where consumption is null or categories is null or abs(consumption - categories) > 10
union all
select year, age_class, 'disposable income is not income minus non-consumption expenditure'
from by_class
where disposable_income is null or non_consumption is null
    or abs(disposable_income - (income - non_consumption)) > 10
union all
select year, age_class, 'surplus is not disposable income minus consumption'
from by_class
where surplus is null or abs(surplus - (disposable_income - consumption)) > 10
union all
select year, age_class, 'surplus is not the sum of its parts'
from by_class
where surplus_parts is null or abs(surplus - surplus_parts) > 10
union all
select year, age_class, 'in-kind total is not the sum of its breakdowns'
from by_class
where year <= 2017 and (
    in_kind is null or in_kind_sources is null or in_kind_uses is null
    or abs(in_kind - in_kind_sources) > 10 or abs(in_kind - in_kind_uses) > 10
)
union all
select year, null, 'item of household_budget_by_age is missing: ' || item
from all_household_items
where workers_item is null
