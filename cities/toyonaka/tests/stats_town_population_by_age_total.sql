{# 町丁目別の年齢別人口で、時点ごと・年齢ごとに、町丁目の行の和が市の行（市全域のファイル）と一致すること（人口・男・女）。
   例外は次の 2 つ。
   - 2015 年 4 月より前: 原典の町丁目別のファイルに載っていない町丁目があるので、和が市の行以下であること
   - 2026 年 4 月 1 日: 原典の町丁目別と市全域で 1 歳ごとの人数が違うので、総数の人口だけを比べる #}

with by_age as (
    select
        as_of_date,
        age_group,
        count(*) filter (where row_type = '市') as city_rows,
        sum(population_total) filter (where row_type = '市') as city_total,
        sum(population_total) filter (where row_type = '町丁') as town_total,
        sum(population_male) filter (where row_type = '市') as city_male,
        sum(population_male) filter (where row_type = '町丁') as town_male,
        sum(population_female) filter (where row_type = '市') as city_female,
        sum(population_female) filter (where row_type = '町丁') as town_female
    from {{ ref('stats_town_population_by_age') }}
    group by as_of_date, age_group
)

select *
from by_age
where city_rows <> 1
    or town_total is null
    or case
        when as_of_date < date '2015-04-01'
            then town_total > city_total or town_male > city_male or town_female > city_female
        when as_of_date = date '2026-04-01'
            then age_group = '総数' and town_total is distinct from city_total
        else town_total is distinct from city_total
            or town_male is distinct from city_male
            or town_female is distinct from city_female
    end
