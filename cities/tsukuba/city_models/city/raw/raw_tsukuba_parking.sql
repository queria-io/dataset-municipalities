{# 駅前広場駐車場一覧の XLSX（市の HP のページ 1001469）。名称の見出しは元のまま「駐輪場名称」 #}
SELECT *
FROM read_csv(
    'data/parking.csv',
    header = true,
    filename = true,
    all_varchar = true
)
