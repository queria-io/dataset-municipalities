{# 町丁目別の世帯数と人口で、町丁目の行数がどの時点も同じこと（原典は人口が 0 の町丁目の行も持つ）。
   町丁目が新設・廃止されたときは、原典を確かめてこの検査を直す。 #}

with counts as (
    select as_of_date, count(*) as towns
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
    group by as_of_date
)

select *
from counts
where towns <> (select towns from counts order by as_of_date desc limit 1)
