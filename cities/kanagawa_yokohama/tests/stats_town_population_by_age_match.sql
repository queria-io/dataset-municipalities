{# 年齢階級別人口の総数の行が、町丁別の世帯数と人口（town_population）と同じ時点にあるとき、同じ区・行の区分・名前の行の
   人口（男・女）と一致すること。2 つの表は別の資料で、時点が同じなら年齢別人口の総数は世帯数と人口の表の人口と同じ。
   どちらかが秘匿している行は比べない。取り込む時点（年齢別は 3 月末、世帯数と人口は 12 月末）が重ならないので、
   今の時点ではこの検査は行を返さない。3 月末の Excel（各月 1 つ）と突き合わせた確認は README にある。 #}

select
    a.as_of_date,
    a.city_code,
    a.row_type,
    a.street_address,
    a.population_male as by_age_male,
    t.population_male as by_town_male,
    a.population_female as by_age_female,
    t.population_female as by_town_female
from {{ ref('town_population_by_age') }} as a
inner join {{ ref('stats_town_population') }} as t
    on t.as_of_date = a.as_of_date
    and t.city_code = a.city_code
    and t.row_type = a.row_type
    and t.street_address is not distinct from a.street_address
where a.age_group = '総数'
    and a.population_total is not null
    and t.population_total is not null
    and (a.population_male <> t.population_male or a.population_female <> t.population_female)
