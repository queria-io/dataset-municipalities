{# オープンデータ一覧の CSV（市の HP のページ 1000082）。pipelines/ods.py が UTF-8 に揃えて置く #}
SELECT *
FROM read_csv(
    'data/open_data_list/*.csv',
    header = true,
    filename = true,
    all_varchar = true
)
