{# 認可保育所等一覧の XLSX（市の HP のページ 1005842）。pipelines/ods.py がシートを CSV にして置く #}
SELECT *
FROM read_csv(
    'data/preschool/nursery.csv',
    header = true,
    filename = true,
    all_varchar = true
)
