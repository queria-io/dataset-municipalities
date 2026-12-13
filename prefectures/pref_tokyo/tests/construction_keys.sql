{# 路上工事とエレベーターの行が (period, line_number) で一意であること、
   路上工事の開始月・終了月が読めていること（読めない行は原典の書き方が変わった印）を確かめる。 #}

with keys as (
    select 'road_works' as table_name, period, line_number from {{ ref('road_works') }}
    union all
    select 'elevator_inspections', period, line_number from {{ ref('elevator_inspections') }}
)

select table_name, period, line_number, 'duplicate' as check_name
from keys
group by all
having count(*) > 1
union all
select 'road_works', period, line_number, 'month not parsed'
from {{ ref('road_works') }}
where start_month is null or end_month is null
