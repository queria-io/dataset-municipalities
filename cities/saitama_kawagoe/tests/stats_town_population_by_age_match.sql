{# 町丁別の年齢別人口の総数が、同じ時点の世帯数・人口の町丁の値と、町丁の名前ごとに一致すること
   （世帯数・人口の表で地区に分かれる町丁は足す。「ヶ」と「ケ」は同じ名前とする）。
   - 男と女は一致する。人口は、2024 年まで一致し、2025 年からの年齢別は性別不詳を含まないので世帯数・人口の表以下
   - 年齢別に無い町丁は、人口が 0 #}

with population as (
    select as_of_date, replace(street_address, 'ヶ', 'ケ') as name,
        sum(population_total) as total, sum(population_male) as male, sum(population_female) as female
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
    group by all
),

ages as (
    select as_of_date, replace(street_address, 'ヶ', 'ケ') as name,
        sum(population_total) as total, sum(population_male) as male, sum(population_female) as female
    from {{ ref('stats_town_population_by_age') }}
    where age_group = '総数'
    group by all
)

select
    coalesce(p.as_of_date, a.as_of_date) as as_of_date,
    coalesce(p.name, a.name) as name,
    p.total as population,
    a.total as by_age
from population as p
full outer join ages as a on a.as_of_date = p.as_of_date and a.name = p.name
where coalesce(p.as_of_date, a.as_of_date) in (select as_of_date from ages)
    and (
        p.name is null
        or (a.name is null and p.total <> 0)
        or a.male <> p.male
        or a.female <> p.female
        or a.total > p.total
        or (a.as_of_date < date '2025-01-01' and a.total <> p.total)
    )
