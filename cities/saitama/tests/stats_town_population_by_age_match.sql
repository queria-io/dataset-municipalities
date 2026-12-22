{# 町丁別・各歳別の人口の町丁ごとの年齢の和（人口・男・女）が、town_population の同じ時点・同じ区・同じ町丁の人口と一致すること。
   年齢別は、秘匿の対象にした町丁（人口が少ない町丁）を近隣の町丁に繰り入れていて、繰り入れた町丁は年齢別に行が無く、
   繰り入れ先の町丁は年齢の和が town_population より大きい。そのため、
   - 年齢別にあって town_population に無い町丁は、無い（落ちる）
   - 年齢の和が town_population より小さい町丁は、無い（落ちる）
   - 年齢の和が大きい町丁は、同じ区で年齢別に行が無い町丁の人口（男・女）の和を超えないこと
   を検査する。繰り入れた町丁が無い区は、年齢の和が town_population とちょうど一致する。 #}

with ages as (
    select
        as_of_date,
        city_code,
        street_address,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code, street_address
),

towns as (
    select *
    from {{ ref('town_population') }}
    where as_of_date in (select as_of_date from ages)
),

absorbed as (
    select
        t.as_of_date,
        t.city_code,
        sum(t.population_total) as population_total,
        sum(t.population_male) as population_male,
        sum(t.population_female) as population_female
    from towns as t
    left join ages as a
        on a.as_of_date = t.as_of_date and a.city_code = t.city_code and a.street_address = t.street_address
    where a.as_of_date is null
    group by t.as_of_date, t.city_code
)

select
    a.as_of_date,
    a.city_code,
    a.street_address,
    a.population_total as by_age,
    t.population_total as by_town,
    coalesce(b.population_total, 0) as absorbed
from ages as a
left join towns as t
    on t.as_of_date = a.as_of_date and t.city_code = a.city_code and t.street_address = a.street_address
left join absorbed as b on b.as_of_date = a.as_of_date and b.city_code = a.city_code
where t.as_of_date is null
    or a.population_total < t.population_total
    or a.population_male < t.population_male
    or a.population_female < t.population_female
    or a.population_total - t.population_total > coalesce(b.population_total, 0)
    or a.population_male - t.population_male > coalesce(b.population_male, 0)
    or a.population_female - t.population_female > coalesce(b.population_female, 0)
