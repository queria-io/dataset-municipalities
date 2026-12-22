{# 福岡市の公称町別・5歳階級別の人口で、年齢階級（21階級）の和が、同じ町丁の総数の行と一致すること（人口・男・女のそれぞれ）。
   秘匿（x）の町丁は階級が全部 NULL になるので、階級が全部 NULL か全部ある（21階級）かのどちらかで、
   全部ある町丁だけ和を比べる。 #}

select
    as_of_date,
    row_order,
    min(street_address) as street_address,
    count(*) filter (where age_group <> '総数') as groups,
    count(population_total) filter (where age_group <> '総数') as filled,
    sum(population_total) filter (where age_group <> '総数') as groups_total,
    sum(population_total) filter (where age_group = '総数') as total,
    sum(population_male) filter (where age_group <> '総数') as groups_male,
    sum(population_male) filter (where age_group = '総数') as male,
    sum(population_female) filter (where age_group <> '総数') as groups_female,
    sum(population_female) filter (where age_group = '総数') as female
from {{ ref('town_population_by_age') }}
group by as_of_date, row_order
having count(*) filter (where age_group = '総数') <> 1
    or count(*) filter (where age_group <> '総数') <> 21
    or count(population_total) filter (where age_group <> '総数') not in (0, 21)
    or (
        count(population_total) filter (where age_group <> '総数') = 21
        and (
            sum(population_total) filter (where age_group <> '総数') is distinct from sum(population_total) filter (where age_group = '総数')
            or sum(population_male) filter (where age_group <> '総数') is distinct from sum(population_male) filter (where age_group = '総数')
            or sum(population_female) filter (where age_group <> '総数') is distinct from sum(population_female) filter (where age_group = '総数')
        )
    )
