{# 町丁別の年齢別人口で、年齢階級の値は 18 階級がそろってあるか、すべて NULL（秘匿）であること。
   値がある町丁は、18 階級の和が総数と一致すること（人口・男・女）。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        max(street_address) as street_address,
        count(population_total) filter (where age_group <> '総数') as bands,
        sum(population_total) filter (where age_group = '総数') as total,
        sum(population_total) filter (where age_group <> '総数') as band_total,
        sum(population_male) filter (where age_group = '総数') as male,
        sum(population_male) filter (where age_group <> '総数') as band_male,
        sum(population_female) filter (where age_group = '総数') as female,
        sum(population_female) filter (where age_group <> '総数') as band_female
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select as_of_date, row_order, street_address, bands, total, band_total
from by_row
where bands not in (0, 18)
    or (
        bands = 18
        and (total is distinct from band_total or male is distinct from band_male or female is distinct from band_female)
    )
