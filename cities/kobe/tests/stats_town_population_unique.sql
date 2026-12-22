{# 町丁目別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であること。
   あわせて、時点・区・行の区分・町丁目の名前でも一意であること。
   名前で一意でないのは、同じ名前の字が 2 つの町コードに分かれている次の 5 つだけで、原典に町コードがあるが、この表には持たない。
   全時点（2001年から）で同じ名前が 2 行あり、妙法寺字円満林は 2025年12月から 3 行ある（1 行は原典が秘匿する行）。
   値は行ごとに違い、どれも区の合計に含まれる。
   妙法寺字兀山・妙法寺字円満林（須磨区）、山田町下谷上字二ツ樋・山田町下谷上字梅木谷・山田町原野字樋詰（北区） #}

select 'row_order' as key, as_of_date, row_order::varchar as value, count(*) as n
from {{ ref('town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select 'name', as_of_date, city_code || row_type || coalesce(street_address, ''), count(*)
from {{ ref('town_population') }}
where not (
    (city_code = '28107' and street_address in ('妙法寺字兀山', '妙法寺字円満林'))
    or (city_code = '28109' and street_address in ('山田町下谷上字二ツ樋', '山田町下谷上字梅木谷', '山田町原野字樋詰'))
)
group by as_of_date, city_code, row_type, street_address
having count(*) > 1

union all

select 'name (known)', as_of_date, city_code || street_address, count(*)
from {{ ref('town_population') }}
where (city_code = '28107' and street_address in ('妙法寺字兀山', '妙法寺字円満林'))
    or (city_code = '28109' and street_address in ('山田町下谷上字二ツ樋', '山田町下谷上字梅木谷', '山田町原野字樋詰'))
group by as_of_date, city_code, street_address
having count(*) not between 2 and 3
