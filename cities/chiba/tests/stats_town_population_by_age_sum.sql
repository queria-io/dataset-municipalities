{# 町丁別の年齢別人口で、どの行も、1 歳ごとの人口の和が同じ行の総数と一致すること（人口・男・女のそれぞれ。差は 0）。
   秘匿された町丁（男性か女性が 3 人以下など）は、1 歳ごとの人口がすべて NULL で、総数だけがある。
   一部の年齢だけが NULL の行があっても落ちる。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        max(population_total) filter (where age_group = '総数') as total,
        max(population_male) filter (where age_group = '総数') as male,
        max(population_female) filter (where age_group = '総数') as female,
        sum(population_total) filter (where age_group <> '総数') as ages_total,
        sum(population_male) filter (where age_group <> '総数') as ages_male,
        sum(population_female) filter (where age_group <> '総数') as ages_female,
        count(population_total) filter (where age_group <> '総数') as known_total,
        count(population_male) filter (where age_group <> '総数') as known_male,
        count(population_female) filter (where age_group <> '総数') as known_female
    from {{ ref('town_population_by_age') }}
    group by as_of_date, row_order
)

select *
from by_row
where total is null
    or male is null
    or female is null
    or known_total not in (0, 101)
    or known_male not in (0, 101)
    or known_female not in (0, 101)
    or (known_total = 101 and ages_total <> total)
    or (known_male = 101 and ages_male <> male)
    or (known_female = 101 and ages_female <> female)
