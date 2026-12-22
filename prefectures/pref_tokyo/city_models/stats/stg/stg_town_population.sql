{# 町丁別の世帯数と人口のステージング。人口・世帯数を INTEGER に型変換し（原典の '-'・'‐' と空欄は NULL）、
   各行の区市町村を決め直す。

   原典の「地域コード」「地域」「町丁別地域階層」の列は、年によって行とずれている。
   1. 1995〜1999年と2001年分は田無市・保谷市の地域コードが1つずつずれている（田無市が国立市と同じ 13215）
   2. 島部は 1995・1997・1998・2001・2006〜2009年分で地域コードが、2008・2009年分で地域の列が行とずれ、
      2010・2011年分は階層の列がずれる（八丈町の総数が階層 1、大字の「末吉」が階層 0）
   3. 2016年分は日の出町の総数の行が「日ノ出町総数」
   そこで行の並びから区市町村を決める。町丁の名前が「〇〇総数」か区市町村の名前である行を区市町村の総数の行とし、
   次の総数の行までの行をその区市町村の町丁とする。地域コードは区市町村の名前から引く
   （名前がある最新の年の地域コード。合併前の田無市・保谷市は 13216・13217）。 #}

with raw as (
    select
        *,
        regexp_replace(street_address, '総数$', '') as head_name
    from {{ ref('raw_town_population') }}
),

city_names as (
    select distinct city_and_county as name
    from raw
),

marked as (
    select
        r.*,
        r.street_address like '%総数' or r.street_address in (select name from city_names) as is_total
    from raw as r
),

blocks as (
    select
        *,
        sum(case when is_total then 1 else 0 end) over (partition by year order by row_order) as block
    from marked
),

resolved as (
    select
        *,
        replace(
            first_value(head_name) over (partition by year, block order by row_order),
            '日ノ出町', '日の出町'
        ) as city_name
    from blocks
),

-- 区市町村の名前 -> 地域コード。名前がある最新の年の原典の地域コードを使う
city_codes as (
    select
        city_and_county as city_name,
        case city_and_county
            when '田無市' then '13216'
            when '保谷市' then '13217'
            else arg_max(city_code, year)
        end as city_code
    from raw
    group by city_and_county
)

select
    cast(r.year as integer) as year,
    r.row_order,
    c.city_code,
    r.city_name as city_and_county,
    case
        when not r.is_total then '町丁'
        when r.city_name = '島部' then '地域区分'
        else '区市町村'
    end as row_type,
    case when r.is_total then null else r.street_address end as street_address,
    {{ stats_integer("replace(replace(r.household_total, '‐', '-'), ',', '')") }} as household_total,
    {{ stats_integer("replace(replace(r.population_total, '‐', '-'), ',', '')") }} as population_total,
    {{ stats_integer("replace(replace(r.population_male, '‐', '-'), ',', '')") }} as population_male,
    {{ stats_integer("replace(replace(r.population_female, '‐', '-'), ',', '')") }} as population_female,
    r.source_url
from resolved as r
left join city_codes as c on c.city_name = r.city_name
