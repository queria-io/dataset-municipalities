{# 町丁別の世帯数と人口の行が、年と原典の行の順番（row_order）で一意であること。
   学区の中で同じ名前の町丁目が 2 行ある年があるので、名前では一意にならない。 #}

select year, row_order, count(*) as n
from {{ ref('stats_town_population') }}
group by year, row_order
having count(*) > 1
