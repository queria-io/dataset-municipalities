{# 町丁別の世帯数と人口の町丁の名前が、前の時点と対応すること。次のどちらかで落ちる。
   - 前の時点に人口が 50 人以上ある名前が無い（町丁の行の欠落、名前の取り違え）。
     「東旭川町豊田(1)」のような番号の付く名前が、番号の無い名前にまとまった場合は除く
   - 名前が空・空白や制御文字・異体字の指定・私用領域の文字を含む
   人口が少ない住所は、住民登録者がいない時点には原典に無いので比べない。 #}

with towns as (
    select as_of_date, street_address, population_total as population
    from {{ ref('stats_town_population') }}
),

dates as (
    select as_of_date, lag(as_of_date) over (order by as_of_date) as previous_date
    from (select distinct as_of_date from towns)
),

removed as (
    select d.as_of_date, p.street_address
    from dates as d
    inner join towns as p on p.as_of_date = d.previous_date
    where p.population >= 50
        and not exists (
            select 1 from towns as t
            where t.as_of_date = d.as_of_date
                and t.street_address in (p.street_address, regexp_replace(p.street_address, '\([0-9]+\)$', ''))
        )
)

select as_of_date, street_address, '無くなった名前' as problem
from removed

union all

select as_of_date, street_address, '読めない名前' as problem
from towns
where street_address is null
    or street_address = ''
    or regexp_matches(street_address, '[\s\p{Cc}\p{Cf}\p{Co}\p{Mn}\x{3000}]')
