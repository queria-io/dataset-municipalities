{# 町名、条丁目別年齢（5歳階級）別人口のステージング。時点を DATE に、人口を INTEGER に型変換し
   （原典の「x」（秘匿）は pipelines で空欄にしてあるので NULL）、行の階層（0 市の合計 / 1 区の合計 / 3 町の小計 / 4 町丁目）を
   行の区分の名前にする。年齢階級の列を、総数と 5 歳階級の行に縦持ちにする（NULL も行として残す）。 #}

with typed as (
    select
        cast(as_of_date as date) as as_of_date,
        row_order,
        city_code,
        city_and_county,
        case area_level
            when '0' then '市'
            when '1' then '区'
            when '3' then '町小計'
            when '4' then '町丁目'
        end as row_type,
        nullif(street_address, '') as street_address,
        {{ stats_integer('population_total') }} as population_total,
        {{ stats_integer('age_0_4') }} as age_0_4,
        {{ stats_integer('age_5_9') }} as age_5_9,
        {{ stats_integer('age_10_14') }} as age_10_14,
        {{ stats_integer('age_15_19') }} as age_15_19,
        {{ stats_integer('age_20_24') }} as age_20_24,
        {{ stats_integer('age_25_29') }} as age_25_29,
        {{ stats_integer('age_30_34') }} as age_30_34,
        {{ stats_integer('age_35_39') }} as age_35_39,
        {{ stats_integer('age_40_44') }} as age_40_44,
        {{ stats_integer('age_45_49') }} as age_45_49,
        {{ stats_integer('age_50_54') }} as age_50_54,
        {{ stats_integer('age_55_59') }} as age_55_59,
        {{ stats_integer('age_60_64') }} as age_60_64,
        {{ stats_integer('age_65_69') }} as age_65_69,
        {{ stats_integer('age_70_74') }} as age_70_74,
        {{ stats_integer('age_75_79') }} as age_75_79,
        {{ stats_integer('age_80_84') }} as age_80_84,
        {{ stats_integer('age_85_89') }} as age_85_89,
        {{ stats_integer('age_90_94') }} as age_90_94,
        {{ stats_integer('age_95_99') }} as age_95_99,
        {{ stats_integer('age_100_plus') }} as age_100_plus,
        source_url
    from {{ ref('raw_town_population_by_age') }}
),

unpivoted as (
    select *
    from typed
    unpivot include nulls (population for age_key in (population_total, age_0_4, age_5_9, age_10_14, age_15_19, age_20_24, age_25_29, age_30_34, age_35_39, age_40_44, age_45_49, age_50_54, age_55_59, age_60_64, age_65_69, age_70_74, age_75_79, age_80_84, age_85_89, age_90_94, age_95_99, age_100_plus))
),

age_groups(age_key, age_group, age_from, age_to) as (
    values
    ('population_total', '総数', null::integer, null::integer),
    ('age_0_4', '0～4歳', 0, 4),
    ('age_5_9', '5～9歳', 5, 9),
    ('age_10_14', '10～14歳', 10, 14),
    ('age_15_19', '15～19歳', 15, 19),
    ('age_20_24', '20～24歳', 20, 24),
    ('age_25_29', '25～29歳', 25, 29),
    ('age_30_34', '30～34歳', 30, 34),
    ('age_35_39', '35～39歳', 35, 39),
    ('age_40_44', '40～44歳', 40, 44),
    ('age_45_49', '45～49歳', 45, 49),
    ('age_50_54', '50～54歳', 50, 54),
    ('age_55_59', '55～59歳', 55, 59),
    ('age_60_64', '60～64歳', 60, 64),
    ('age_65_69', '65～69歳', 65, 69),
    ('age_70_74', '70～74歳', 70, 74),
    ('age_75_79', '75～79歳', 75, 79),
    ('age_80_84', '80～84歳', 80, 84),
    ('age_85_89', '85～89歳', 85, 89),
    ('age_90_94', '90～94歳', 90, 94),
    ('age_95_99', '95～99歳', 95, 99),
    ('age_100_plus', '100歳以上', 100, null::integer)
)

select
    l.as_of_date,
    l.row_order,
    l.city_code,
    l.city_and_county,
    l.row_type,
    l.street_address,
    a.age_group,
    a.age_from,
    a.age_to,
    l.population as population_total,
    l.source_url
from unpivoted as l
inner join age_groups as a on a.age_key = l.age_key
