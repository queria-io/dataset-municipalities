{# 男女計が男と女の和と一致すること（千人単位の丸めの範囲、差 1 まで）、就業者数が自営業主数・
   家族従業者数・雇用者数の和を超えないこと、非正規の職員・従業員とパート・アルバイトの関係
   （正規と非正規の和が雇用者数を超えない、パート・アルバイトが非正規を超えない）、
   常雇が雇用者数を超えないことを確かめる。
   就業者数は従業上の地位が不詳の就業者を含むので、自営業主数・家族従業者数・雇用者数の和より
   大きくなる（差は最大 87 千人）。雇用者数は役員を含むので、正規と非正規の和は雇用者数より小さい。 #}

with by_sex as (
    pivot (
        select year, quarter, item, sex, value
        from {{ ref('labour_force_status_quarterly') }}
    )
    on sex using first(value)
),

by_item as (
    pivot (
        select year, quarter, sex, item, value
        from {{ ref('labour_force_status_quarterly') }}
    )
    on item using first(value)
)

select year, quarter, item as detail, '男女計 <> 男 + 女' as check_name
from by_sex
where abs("男女計" - "男" - "女") > 1
union all
select year, quarter, sex, '就業者数 < 自営業主数 + 家族従業者数 + 雇用者数'
from by_item
where "就業者数" + 1
    < "就業者数／自営業主数" + "就業者数／家族従業者数" + "就業者数／雇用者数"
union all
select year, quarter, sex, '正規 + 非正規 > 雇用者数'
from by_item
where "就業者数／雇用者数／うち正規の職員・従業員"
    + "就業者数／雇用者数／うち非正規の職員・従業員" > "就業者数／雇用者数" + 1
union all
select year, quarter, sex, 'パート・アルバイト > 非正規'
from by_item
where "就業者数／雇用者数／うち非正規の職員・従業員／うちパート・アルバイト"
    > "就業者数／雇用者数／うち非正規の職員・従業員" + 1
union all
select year, quarter, sex, '常雇 > 雇用者数'
from by_item
where "就業者数／雇用者数／うち常雇" > "就業者数／雇用者数" + 1
