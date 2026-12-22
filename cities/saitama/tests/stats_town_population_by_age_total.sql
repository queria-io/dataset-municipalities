{# 町丁別・各歳別の人口で、どの町丁にも 0 歳から 99 歳、100 歳以上、年齢不詳の 102 行がそろい（階級の読み落としや重複で落ちる）、
   各行の総数が男と女の和に一致し、年齢の下限・上限が年齢の名前と合うこと。
   原典に総数の行は無いので、年齢の和は town_population の人口と by_age_match・by_age_ward_total の検査で照合する。 #}

with by_town as (
    select
        as_of_date,
        city_and_county,
        street_address,
        count(*) as ages,
        count(distinct age_group) as distinct_ages,
        count(*) filter (where age_group not in ('100歳以上', '年齢不詳') and age_from = age_to
            and age_group = age_from || '歳') as single_ages,
        count(*) filter (where age_group = '100歳以上' and age_from = 100 and age_to is null) as over_hundred,
        count(*) filter (where age_group = '年齢不詳' and age_from is null and age_to is null) as unknown_ages,
        count(*) filter (where population_total is null or population_male is null or population_female is null
            or population_total <> population_male + population_female) as bad_rows
    from {{ ref('town_population_by_age') }}
    group by as_of_date, city_and_county, street_address
)

select *
from by_town
where ages <> 102
    or distinct_ages <> 102
    or single_ages <> 100
    or over_hundred <> 1
    or unknown_ages <> 1
    or bad_rows > 0
