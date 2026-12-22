{# 町丁別の世帯数と人口で、どの時点の町丁の名前も、最新の時点にもあること（町丁の行は減らず、名前も変わらない）。
   原典の町丁の名前が変わったとき、町丁の名前の読み違いで、一部の時点だけ名前が違うと落ちる。 #}

select distinct as_of_date, street_address
from {{ ref('stats_town_population') }}
where row_type = '町丁'
    and street_address not in (
        select street_address
        from {{ ref('stats_town_population') }}
        where row_type = '町丁'
            and as_of_date = (select max(as_of_date) from {{ ref('stats_town_population') }})
    )
