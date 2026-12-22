{# 町丁別の年齢階級別人口で、年齢階級（5 歳階級・100 歳以上・年齢不詳）の和が総数の行と一致すること
   （人口・男・女のそれぞれ。区の合計の行と町丁の行）。階級の読み落としや、階級の取り違えで和がずれると落ちる。
   100 歳以上は、原典の 100〜104 歳・105〜109 歳・110〜114 歳・115 歳以上の合計。
   年齢不詳の行は 2004 年 6 月末までの Excel にあり、総数に含まれる。
   原典の数字の誤りで和が合わない行は、確かめた 17 件を exceptions に書いている（時点・区・町丁・列）。
   2025 年 12 月末の浮島町は、人口が少ないため階級がすべて秘匿（X、NULL）で総数だけに値がある。階級の和が NULL の行は比べない。 #}

with exceptions as (
    select *
    from (
        values
        (date '1999-03-31', '中原区', '上小田中２丁目', 'population_total'),
        (date '1999-03-31', '中原区', '上小田中２丁目', 'population_male'),
        (date '1999-06-30', '高津区', '二子１丁目', 'population_total'),
        (date '1999-09-30', '高津区', '二子１丁目', 'population_male'),
        (date '2000-03-31', '中原区', '井田中ノ町', 'population_female'),
        (date '2001-06-30', '中原区', '井田中ノ町', 'population_total'),
        (date '2002-03-31', '高津区', '二子４丁目', 'population_female'),
        (date '2003-12-31', '中原区', '上小田中２丁目', 'population_total'),
        (date '2003-12-31', '中原区', '上小田中２丁目', 'population_male'),
        (date '2003-12-31', '中原区', '上小田中２丁目', 'population_female'),
        (date '2004-06-30', '中原区', '上小田中２丁目', 'population_total'),
        (date '2004-09-30', '中原区', '木月伊勢町', 'population_female'),
        (date '2005-06-30', '高津区', '溝口３丁目', 'population_male'),
        (date '2005-12-31', '中原区', '上小田中１丁目', 'population_male'),
        (date '2006-03-31', '中原区', '上小田中２丁目', 'population_total'),
        (date '2006-06-30', '高津区', '二子２丁目', 'population_total'),
        (date '2024-03-31', '中原区', '', 'population_total')
    ) as t (as_of_date, city_and_county, street_address, measure)
),

measures as (
    select as_of_date, city_and_county, row_type, coalesce(street_address, '') as street_address, age_group,
        'population_total' as measure, population_total as value
    from {{ ref('town_population_by_age') }}
    union all
    select as_of_date, city_and_county, row_type, coalesce(street_address, ''), age_group,
        'population_male', population_male
    from {{ ref('town_population_by_age') }}
    union all
    select as_of_date, city_and_county, row_type, coalesce(street_address, ''), age_group,
        'population_female', population_female
    from {{ ref('town_population_by_age') }}
),

sums as (
    select
        as_of_date,
        city_and_county,
        row_type,
        street_address,
        measure,
        sum(value) filter (where age_group <> '総数') as parts,
        count(*) filter (where age_group = '総数') as total_rows,
        sum(value) filter (where age_group = '総数') as total
    from measures
    group by as_of_date, city_and_county, row_type, street_address, measure
)

select s.*
from sums as s
left join exceptions as e
    on e.as_of_date = s.as_of_date
    and e.city_and_county = s.city_and_county
    and e.street_address = s.street_address
    and e.measure = s.measure
where e.as_of_date is null
    and (s.total_rows <> 1 or (s.parts is not null and s.parts is distinct from s.total))
