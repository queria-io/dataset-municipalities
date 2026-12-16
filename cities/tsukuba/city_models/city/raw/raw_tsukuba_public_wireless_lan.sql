{# 公衆無線LANアクセスポイント一覧の CSV（市の HP のページ 1006152）。
   pipelines/ods.py が UTF-8 に揃えて data/public_wireless_lan/ に置く。
   ファイル名は時点で変わる（public_wireless_lan202412.csv など）ので、名前では指さない #}
SELECT *
FROM read_csv(
    'data/public_wireless_lan/*.csv',
    header = true,
    filename = true,
    all_varchar = true
)
