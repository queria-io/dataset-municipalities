{# 東京の労働力（四半期平均の第3表）のステージング。
   区分の見出しを2020年1〜3月期の表以外の書き方にそろえる。2003年7〜9月期の表は
   「就業者」「就業者／自営業主」のように「数」が付かない。2020年1〜3月期の表の男は
   「就業者数／」を省いて「自営業主数」「雇用者数」「うち正規の職員・従業員」と書く。
   2014〜2017年の表の「うち常雇（再掲）」は「うち常雇」にする。
   値は小数1桁の DECIMAL に型変換し、原典の「…」（該当なし）・「-」（該当する者がいない区分）と
   空欄（未公表の四半期）は NULL。
   同じ四半期の値は複数の表に載り、基準人口を切り替えた表は直前の四半期の値を新しい基準で
   計算し直している。四半期ごとに、値のあるうち最も新しい表の値を使う。
   どの表にも値の無い区分の行は残さない。 #}

with source as (
    select
        cast(report_year as integer) as report_year,
        cast(report_quarter as integer) as report_quarter,
        cast(year as integer) as year,
        cast(quarter as integer) as quarter,
        sex,
        case replace(item, '（再掲）', '')
            when '就業者' then '就業者数'
            when '就業者／自営業主' then '就業者数／自営業主数'
            when '就業者／家族従業者' then '就業者数／家族従業者数'
            when '就業者／雇用者' then '就業者数／雇用者数'
            when '就業者／雇用者／うち常雇' then '就業者数／雇用者数／うち常雇'
            when '自営業主数' then '就業者数／自営業主数'
            when '家族従業者数' then '就業者数／家族従業者数'
            when '雇用者数' then '就業者数／雇用者数'
            when 'うち正規の職員・従業員' then '就業者数／雇用者数／うち正規の職員・従業員'
            when 'うち非正規の職員・従業員' then '就業者数／雇用者数／うち非正規の職員・従業員'
            else replace(item, '（再掲）', '')
        end as item,
        try_cast(nullif(trim(value), '') as decimal(8, 1)) as value
    from {{ ref('raw_labour_force_status_quarterly') }}
)

select
    year,
    quarter,
    sex,
    item,
    value,
    report_year,
    report_quarter
from source
where value is not null
qualify row_number() over (
    partition by year, quarter, sex, item
    order by report_year desc, report_quarter desc
) = 1
