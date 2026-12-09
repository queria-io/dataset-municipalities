{# 4つの四半期の平均が labour_force（年平均の第1表）の就業者数・自営業主数・雇用者数・正規・非正規・
   パート・アルバイト・常雇の値と一致することを確かめる。年平均は各月の平均なので四半期の平均と
   同じになるはずで、千人単位の丸めの分だけ差が出る（差 1 まで許す）。
   2011年・2015年・2016年・2020年・2021年は除く。基準人口を切り替えた表が、その年の一部の
   四半期だけを新しい基準で計算し直しているので、4四半期の基準が混ざるか、年平均と基準が違う。
   比べる行が 300 未満のときは、突き合わせが空振りしているので失敗させる。 #}

with quarterly_mean as (
    select year, sex, item, avg(value) as mean_value
    from {{ ref('labour_force_status_quarterly') }}
    where year not in (2011, 2015, 2016, 2020, 2021)
    group by all
    having count(value) = 4
),

annual as (
    select year, sex, replace(item, '労働力人口／', '') as item, value
    from {{ ref('labour_force') }}
    where category = '就業状態' and unit = '千人' and item like '労働力人口／就業者数%'
),

compared as (
    select q.year, q.sex, q.item, q.mean_value, a.value
    from quarterly_mean as q
    inner join annual as a using (year, sex, item)
)

select year, sex, item, mean_value, value, 'mean <> annual' as check_name
from compared
where abs(mean_value - value) > 1
union all
select null, null, null, null, null, 'too few rows compared'
where (select count(*) from compared) < 300
