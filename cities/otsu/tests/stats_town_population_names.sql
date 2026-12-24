{# 町丁別の世帯数と人口の名前が読み違えられていないこと。
   - 名前が空・空白や制御文字・私用領域の文字を含むと落ちる
   - 学区の名前が途中の時点だけ無くなる（後の時点でまた現れる）と落ちる
   - 町丁の行の数が、直前の時点より 2 割以上減ると落ちる（町丁の読み落とし）
   町丁の名前は、原典が小さい町丁を合算・分割するので、時点の間で比べない。 #}

with districts as (
    select distinct as_of_date, street_address
    from {{ ref('stats_town_population') }}
    where row_type = '学区'
),

dates as (
    select as_of_date, row_number() over (order by as_of_date) as i
    from (select distinct as_of_date from districts)
),

gaps as (
    select as_of_date, street_address
    from (
        select d.*, t.i, lead(t.i) over (partition by d.street_address order by t.i) as next_i
        from districts as d
        inner join dates as t on t.as_of_date = d.as_of_date
    )
    where next_i > i + 1
),

counts as (
    select as_of_date, count(*) as towns, lag(count(*)) over (order by as_of_date) as previous
    from {{ ref('stats_town_population') }}
    where row_type = '町丁'
    group by as_of_date
)

select as_of_date, street_address, 'gap' as problem
from gaps

union all

select as_of_date, null, 'towns'
from counts
where towns < previous * 0.8

union all

select as_of_date, street_address, 'name'
from {{ ref('stats_town_population') }}
where row_type <> '市'
    and (
        street_address is null
        or street_address = ''
        or regexp_matches(street_address, '[\s\p{Cc}\p{Co}\x{3000}]')
    )
