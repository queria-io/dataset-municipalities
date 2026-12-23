{# どの行も、総数と 0歳 から 99歳、100歳以上の 102 行がそろい、階級の名前と下限・上限が対応していること。 #}

select as_of_date, row_type, street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, row_type, street_address
having count(*) <> 102
    or count(distinct age_group) <> 102
    or count(*) filter (where age_group = '総数') <> 1

union all

select as_of_date, row_type, street_address
from {{ ref('stats_town_population_by_age') }}
where case
        when age_group = '総数' then age_from is not null or age_to is not null
        when age_group = '100歳以上' then age_from is distinct from 100 or age_to is not null
        else age_from is null or age_from < 0 or age_from > 99 or age_to is distinct from age_from
            or age_group <> age_from || '歳'
    end
    or row_type not in ('市', '町丁')
    or (row_type = '市') <> (street_address is null)
