{# 世帯数は全市の行にあり（0 より大きく、人口以下）、町丁の行は NULL であること。 #}

select *
from {{ ref('stats_town_population') }}
where case
        when row_type = '市' then household_total is null or household_total <= 0 or household_total > population_total
        else household_total is not null
    end
