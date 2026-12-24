{# 町丁の行の人口・男・女の和が市の行と一致すること。世帯数は、区切りが違う町を NULL にするので和が市の行を超えないこと。 #}

select
    as_of_date,
    sum(population_total) filter (where row_type = '市') as city,
    sum(population_total) filter (where row_type = '町丁') as towns
from {{ ref('stats_town_population') }}
group by as_of_date
having city is distinct from towns
    or sum(population_male) filter (where row_type = '市') is distinct from sum(population_male) filter (where row_type = '町丁')
    or sum(population_female) filter (where row_type = '市') is distinct from sum(population_female) filter (where row_type = '町丁')
    or sum(household_total) filter (where row_type = '町丁') > sum(household_total) filter (where row_type = '市')
