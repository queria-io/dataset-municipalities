{# 年齢階級別人口で、丁目の行（町丁目の下の行）の和が、親の町丁目の行を超えないこと（年齢階級ごと、男・女のそれぞれ）。
   親は row_order で直前にある町丁目の行。原典の注記のとおり、字にあたる丁を載せない町丁目があるので、和が親より少ない
   ことがある（親と丁目の行にすべて値がある年齢階級・男女ごとの 58 万 4,790 件のうち、少ないのは 304 件）。 #}

with rows as (
    select
        *,
        sum(case when row_type = '町丁目' then 1 else 0 end) over (
            partition by as_of_date, age_group order by row_order
        ) as parent_no
    from {{ ref('town_population_by_age') }}
    where row_type in ('町丁目', '丁目')
),

by_parent as (
    select
        as_of_date,
        age_group,
        parent_no,
        max(street_address) filter (where row_type = '町丁目') as parent,
        max(population_male) filter (where row_type = '町丁目') as parent_male,
        max(population_female) filter (where row_type = '町丁目') as parent_female,
        sum(population_male) filter (where row_type = '丁目') as sub_male,
        sum(population_female) filter (where row_type = '丁目') as sub_female
    from rows
    group by as_of_date, age_group, parent_no
)

select *
from by_parent
where sub_male > parent_male or sub_female > parent_female
