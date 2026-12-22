{# 町丁別の年齢別人口で、どの行も総数が NULL でなく、年齢階級が 19 階級すべて数値か、すべて NULL（秘匿）のどちらかであり、
   数値の行は、19 階級の和が同じ行の総数と一致すること（差は 0）。市内全域の行は秘匿されない。
   一部の階級だけが NULL の行や、階級の和がずれる行（階級の取り違え・読み違い）があると落ちる。 #}

with by_row as (
    select
        as_of_date,
        row_order,
        any_value(row_type) as row_type,
        max(population_total) filter (where age_group = '総数') as total,
        sum(population_total) filter (where age_group <> '総数') as ages_total,
        count(population_total) filter (where age_group <> '総数') as known
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, row_order
)

select *
from by_row
where total is null
    or known not in (0, 19)
    or (known = 0 and row_type <> '町丁')
    or (known = 19 and ages_total <> total)
