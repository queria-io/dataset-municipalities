{# 介護保険事業所一覧の XLSX（市の HP のページ 1001267）。pipelines/ods.py がシートを CSV にして置く #}
SELECT *
FROM read_csv(
    'data/care_service.csv',
    header = true,
    filename = true,
    all_varchar = true
)
