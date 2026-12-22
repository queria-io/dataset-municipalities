{# 町丁別・各歳別の人口で、時点・区ごとに、年齢の和（人口・男・女）が town_population の町丁の和と一致すること。
   原典に区の合計の行は無いので、世帯数と人口の CSV と年齢別の CSV という別々のファイルの区ごとの和を突き合わせる。
   年齢別は人口が少ない町丁を近隣の町丁に繰り入れるが、繰り入れた分は区の和に含まれるので、区の和は一致する。
   どちらかの町丁の行を 1 つ読み落とす・人口が 1 人ずれると落ちる。 #}

with ages as (
    select
        as_of_date,
        city_code,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code
),

towns as (
    select
        as_of_date,
        city_code,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population') }}
    group by as_of_date, city_code
)

select
    a.as_of_date,
    a.city_code,
    a.population_total as by_age,
    t.population_total as by_town,
    a.population_male as by_age_male,
    t.population_male as by_town_male,
    a.population_female as by_age_female,
    t.population_female as by_town_female
from ages as a
left join towns as t on t.as_of_date = a.as_of_date and t.city_code = a.city_code
where t.as_of_date is null
    or a.population_total <> t.population_total
    or a.population_male <> t.population_male
    or a.population_female <> t.population_female
