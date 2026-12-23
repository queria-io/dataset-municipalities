{# どの町丁も、総数と 0～4歳 から 80～84歳、85歳以上の 19 行がそろい、階級の名前と下限・上限が対応していること。 #}

select as_of_date, street_address
from {{ ref('stats_town_population_by_age') }}
group by as_of_date, street_address
having count(*) <> 19
    or count(distinct age_group) <> 19
    or count(*) filter (where age_group = '総数') <> 1

union all

select as_of_date, street_address
from {{ ref('stats_town_population_by_age') }}
where case
        when age_group = '総数' then age_from is not null or age_to is not null
        when age_group = '85歳以上' then age_from is distinct from 85 or age_to is not null
        else age_from is null or age_from % 5 <> 0 or age_from > 80 or age_to is distinct from age_from + 4
            or age_group <> age_from || '～' || age_to || '歳'
    end
    or row_type <> '町丁' or street_address is null
