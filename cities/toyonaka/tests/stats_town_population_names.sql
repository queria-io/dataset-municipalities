{# 町丁目の名前を 2 つの表でそろえられていること。年齢別人口の町丁目（人口が 1 人以上）は、
   町丁別の世帯数と人口のどこかの時点にある。異体字や「蛍」「螢」の表記がそろわないと落ちる。 #}

select distinct as_of_date, street_address
from {{ ref('stats_town_population_by_age') }}
where row_type = '町丁' and age_group = '総数' and population_total > 0
    and street_address not in (
        select street_address from {{ ref('stats_town_population') }} where row_type = '町丁'
    )
