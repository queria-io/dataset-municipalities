-- 都営地下鉄各駅のエレベーター点検・工事日程（東京都交通局）。期間ごとに一番新しい原本の行
select *
from {{ ref('stg_construction_elevator_inspections') }}
order by period, line_number
