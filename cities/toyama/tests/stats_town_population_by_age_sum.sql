{# 町丁別の年齢別人口で、どの行も次のとおりであること。
   - 1 歳ごとの人口（0歳〜100歳と 101歳以上）の和が、同じ行の総数と一致する（人口・男・女のそれぞれ。差は 0）。
     原典の 2022-03-31 の富山地域の行だけ、男の 1 歳ごとの和と人口の 1 歳ごとの和が総数より 1 大きい（33歳の値が 1 大きい）。その差のまま取り込んでいて、この差と違っても落ちる
   - 秘匿された行（年齢ごとの値が全部 NULL）では、1 歳ごとの人口が 102 階級そろって NULL で、総数が NULL でないときの男・女も NULL でない（総数だけ値がある）
   - 秘匿されていない行では、1 歳ごとの人口が 102 階級そろってあり、総数・男・女にも値がある
   一部の年齢だけが NULL の行や、年齢の取り違えで落ちる。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        row_type,
        max(street_address) as street_address,
        max(population_total) filter (where age_group = '総数') as total,
        max(population_male) filter (where age_group = '総数') as male,
        max(population_female) filter (where age_group = '総数') as female,
        sum(population_total) filter (where age_group <> '総数') as ages_total,
        sum(population_male) filter (where age_group <> '総数') as ages_male,
        sum(population_female) filter (where age_group <> '総数') as ages_female,
        count(population_total) filter (where age_group <> '総数') as known_total,
        count(population_male) filter (where age_group <> '総数') as known_male,
        count(population_female) filter (where age_group <> '総数') as known_female
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order, row_type
),

expected as (
    select
        *,
        case when as_of_date = date '2022-03-31' and row_type = '地域' and street_address = '富山地域' then 1 else 0 end as male_diff
    from by_row
)

select *
from expected
where (
        -- 秘匿されていない行
        known_total = 102
        and (
            total is null
            or male is null
            or female is null
            or known_male <> 102
            or known_female <> 102
            or ages_total - male_diff <> total
            or ages_male - male_diff <> male
            or ages_female <> female
        )
    )
    or (
        -- 秘匿された行
        known_total = 0
        and (
            known_male <> 0
            or known_female <> 0
            or (total is null) <> (male is null)
            or (total is null) <> (female is null)
            or row_type in ('市', '地域')
        )
    )
    or known_total not in (0, 102)
