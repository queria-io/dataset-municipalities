{# 町丁目別の年齢別人口で、時点・区ごとに、1 歳ごとの人口の和が、同じ時点の町丁目別の世帯数と人口（town_population）の
   区の合計の行と一致すること（人口・男・女のそれぞれ。差は 0）。年齢別人口には区の合計の行が無いので、区役所・出張所別の
   人口（2009 年までは Excel の区の合計）と照らす。2005 年 1 月末より前の時点（2003 年 3 月末、2003・2004 年 12 月末）は、
   人口の表に同じ時点が無いので比べない。町丁目の読み落としや、区の読み違いで和がずれると落ちる。
   秘匿された町丁目（x、NULL）は近隣の町丁目（@）に合算されているので、NULL を除いた和が区の合計と一致する。 #}

with age as (
    select
        as_of_date,
        city_code,
        sum(population_total) as population_total,
        sum(population_male) as population_male,
        sum(population_female) as population_female
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_code
)

select
    a.as_of_date,
    a.city_code,
    a.population_total as by_age_total,
    t.population_total as ward_total,
    a.population_male as by_age_male,
    t.population_male as ward_male,
    a.population_female as by_age_female,
    t.population_female as ward_female
from age as a
inner join {{ ref('stats_town_population') }} as t
    on t.as_of_date = a.as_of_date
    and t.city_code = a.city_code
    and t.row_type = '区'
where a.population_total is distinct from t.population_total
    or a.population_male is distinct from t.population_male
    or a.population_female is distinct from t.population_female
