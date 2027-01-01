{# 町丁目別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であること。
   あわせて、時点・区・行の区分・町丁目の名前でも一意であること。
   名前で一意でないのは、同じ名前の字が 2 つの町コードに分かれている次の 5 つだけで、原典に町コードがあるが、この表には持たない。
   全時点（2001年から）で同じ名前が 2 行あり、妙法寺字円満林は 2025年12月31日から 3 行ある（1 行は原典が秘匿する行）。
   値は行ごとに違い、どれも区の合計に含まれる。
   妙法寺字兀山・妙法寺字円満林（須磨区）、山田町下谷上字二ツ樋・山田町下谷上字梅木谷・山田町原野字樋詰（北区） #}

select 'row_order' as key, as_of_date, row_order::varchar as value, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select 'name', as_of_date, city_code || row_type || coalesce(street_address, ''), count(*)
from {{ ref('stats_town_population') }}
where not (
    (city_code = '28107' and street_address in ('妙法寺字兀山', '妙法寺字円満林'))
    or (city_code = '28109' and street_address in ('山田町下谷上字二ツ樋', '山田町下谷上字梅木谷', '山田町原野字樋詰'))
)
group by as_of_date, city_code, row_type, street_address
having count(*) > 1

union all

{# 同名の字 5 つが、全時点で 2 行（妙法寺字円満林は 2025年12月31日から 3 行）であること。ある時点で 0 行でも検出する。 #}
select 'name (known)', d.as_of_date, k.city_code || k.street_address, count(t.row_order)
from (select distinct as_of_date from {{ ref('stats_town_population') }}) as d
cross join (
    values
        ('28107', '妙法寺字兀山'),
        ('28107', '妙法寺字円満林'),
        ('28109', '山田町下谷上字二ツ樋'),
        ('28109', '山田町下谷上字梅木谷'),
        ('28109', '山田町原野字樋詰')
) as k(city_code, street_address)
left join {{ ref('stats_town_population') }} as t
    on t.as_of_date = d.as_of_date and t.city_code = k.city_code and t.street_address = k.street_address
group by d.as_of_date, k.city_code, k.street_address
having count(t.row_order) != case
    when k.street_address = '妙法寺字円満林' and d.as_of_date >= date '2025-12-31' then 3
    else 2
end
