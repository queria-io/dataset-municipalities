{# 町丁別の年齢階級別人口で、時点・区ごとに、町丁の総数の行の和が区の合計の総数の行と一致すること
   （人口・男・女のそれぞれ）。区の読み違いや、町丁のブロックの読み落としで和がずれると落ちる。
   原典の Excel で和が合わない時点・区・列は、exceptions に書いている。
   - 2003 年 12 月末の中原区と 2005 年 12 月末の中原区は、町丁の総数の行の数字の誤り（stats_town_population_by_age_total.sql の例外と同じ町丁）による
   - 1998 年 12 月末の中原区（9 人）と高津区（16 人）、2000 年 12 月末の中原区（男と女が各 1 人で、計は一致）、2002 年 12 月末の高津区（1 人）、2025 年 12 月末の川崎区（1 人）は、原因を原典で確かめられていない差
   2025 年 12 月末から、人口が少ない町丁の総数は秘匿（X、NULL）で、NULL を除いた和と比べる。 #}

with exceptions as (
    select *
    from (
        values
        (date '1998-12-31', '中原区', 'population_female'),
        (date '1998-12-31', '中原区', 'population_male'),
        (date '1998-12-31', '中原区', 'population_total'),
        (date '1998-12-31', '高津区', 'population_female'),
        (date '1998-12-31', '高津区', 'population_male'),
        (date '1998-12-31', '高津区', 'population_total'),
        (date '2000-12-31', '中原区', 'population_female'),
        (date '2000-12-31', '中原区', 'population_male'),
        (date '2002-12-31', '高津区', 'population_male'),
        (date '2002-12-31', '高津区', 'population_total'),
        (date '2003-12-31', '中原区', 'population_female'),
        (date '2003-12-31', '中原区', 'population_male'),
        (date '2003-12-31', '中原区', 'population_total'),
        (date '2005-12-31', '中原区', 'population_male'),
        (date '2025-12-31', '川崎区', 'population_male'),
        (date '2025-12-31', '川崎区', 'population_total')
    ) as t (as_of_date, city_and_county, measure)
),

measures as (
    select as_of_date, city_and_county, row_type, 'population_total' as measure, population_total as value
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
    union all
    select as_of_date, city_and_county, row_type, 'population_male', population_male
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
    union all
    select as_of_date, city_and_county, row_type, 'population_female', population_female
    from {{ ref('town_population_by_age') }}
    where age_group = '総数'
),

sums as (
    select
        as_of_date,
        city_and_county,
        measure,
        count(*) filter (where row_type = '区') as ward_rows,
        sum(value) filter (where row_type = '区') as ward_total,
        sum(value) filter (where row_type = '町丁') as town_total
    from measures
    group by as_of_date, city_and_county, measure
)

select s.*
from sums as s
left join exceptions as e
    on e.as_of_date = s.as_of_date
    and e.city_and_county = s.city_and_county
    and e.measure = s.measure
where e.as_of_date is null
    and (s.ward_rows <> 1 or s.ward_total is distinct from s.town_total)
