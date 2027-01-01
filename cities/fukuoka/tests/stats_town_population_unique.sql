{# 福岡市の公称町別の世帯数と人口の行が、時点と原典の行の順番（row_order）で一意であり、
   時点・区・行の区分・町丁の名前でも一意であること。
   名前で一意でないのは、原典の 2002 年 7 月のシートで、東区の「美和台新町」が 2 行ある（1 行は世帯数 3・人口 6 の行で、
   区の合計にはこの行も含まれる。本来の名前は原典から分からないので 2 行とも残す）。その 1 時点だけ除く。 #}

select 'row_order' as key, as_of_date, row_order::varchar as value, count(*) as n
from {{ ref('stats_town_population') }}
group by as_of_date, row_order
having count(*) > 1

union all

select 'name', as_of_date, city_code || row_type || coalesce(street_address, ''), count(*)
from {{ ref('stats_town_population') }}
where not (as_of_date = date '2002-07-31' and city_code = '40131' and street_address = '美和台新町')
group by as_of_date, city_code, row_type, street_address
having count(*) > 1
