{# 1行 = 四半期 × 男女 × 区分であること、各四半期・区分に男女計・男・女の3行がそろうこと、
   1997年1〜3月期から最新の四半期まで欠けが無いこと、就業者数・自営業主数・家族従業者数・雇用者数が
   毎四半期そろうこと、常雇が2017年10〜12月期まで、正規の職員・従業員・非正規の職員・従業員・
   パート・アルバイトが2013年1〜3月期から毎四半期そろうことを確かめる。 #}

with by_key as (
    select year, quarter, sex, item, count(*) as row_count
    from {{ ref('labour_force_status_quarterly') }}
    group by all
),

by_item as (
    select year, quarter, item, count(*) as sex_count
    from by_key
    group by all
),

by_period as (
    select
        year,
        quarter,
        count(*) filter (
            where item in (
                '就業者数', '就業者数／自営業主数', '就業者数／家族従業者数', '就業者数／雇用者数'
            )
        ) as base_count,
        count(*) filter (where item = '就業者数／雇用者数／うち常雇') as permanent_count,
        count(*) filter (
            where item in (
                '就業者数／雇用者数／うち正規の職員・従業員',
                '就業者数／雇用者数／うち非正規の職員・従業員',
                '就業者数／雇用者数／うち非正規の職員・従業員／うちパート・アルバイト'
            )
        ) as regular_count
    from by_item
    group by all
),

bounds as (
    select
        min(year * 4 + quarter) as first_period,
        max(year * 4 + quarter) as last_period,
        count(*) as period_count
    from by_period
)

select year, quarter, sex, item, 'duplicate or invalid quarter' as check_name
from by_key
where row_count > 1 or quarter not between 1 and 4
union all
select year, quarter, null, item, 'missing sex' as check_name
from by_item
where sex_count <> 3
union all
select year, quarter, null, null, 'missing base item' as check_name
from by_period
where base_count <> 4
union all
select year, quarter, null, '就業者数／雇用者数／うち常雇', 'permanent employees out of range' as check_name
from by_period
where permanent_count <> case when year * 10 + quarter <= 20174 then 1 else 0 end
union all
select year, quarter, null, null, 'regular / non-regular items out of range' as check_name
from by_period
where regular_count <> case when year * 10 + quarter >= 20131 then 3 else 0 end
union all
select null, null, null, null, 'period gap' as check_name
from bounds
where first_period <> 1997 * 4 + 1 or last_period - first_period + 1 <> period_count
