{# 丁目・字の行（町丁目の下の行）の和が、親の町丁目の行と合うこと（世帯数と人口）。
   親は row_order で直前にある町丁目の行。原典では町丁目の下の番・丁目・字・「下記以外」の行の和が親と一致するが、
   番の行は取り込まないので、番の行が並ぶ町丁目では子の和が親より小さくなる。
   - 子に「下記以外」の行がある町丁目は、子の和が親を超えないこと
   - 子に「下記以外」の行がない町丁目は、子の和が親と一致すること。
     2006 年だけは字の行しか載せない町丁目（鍋屋上野町・高須賀町・八田町・露橋町・中須町・富田町の大字）があり、
     子の和が親より小さい年として除く。 #}

with rows as (
    select
        *,
        sum(case when row_type = '町丁目' then 1 else 0 end) over (partition by year order by row_order) as parent_no
    from {{ ref('stats_town_population') }}
    where row_type in ('町丁目', '丁目・字')
),

by_parent as (
    select
        year,
        parent_no,
        max(street_address) filter (where row_type = '町丁目') as parent,
        max(household_total) filter (where row_type = '町丁目') as parent_household,
        max(population_total) filter (where row_type = '町丁目') as parent_population,
        sum(household_total) filter (where row_type = '丁目・字') as sub_household,
        sum(population_total) filter (where row_type = '丁目・字') as sub_population,
        bool_or(street_address like '%下記以外') filter (where row_type = '丁目・字') as has_rest
    from rows
    group by year, parent_no
)

select *
from by_parent
where sub_population is not null
    and (
        sub_household > parent_household or sub_population > parent_population
        or (
            not has_rest and year <> 2006
            and (sub_household <> parent_household or sub_population <> parent_population)
        )
    )
