{# 私立幼稚園・認定こども園一覧の XLSX（市の HP のページ 1005665）。pipelines/ods.py がシートを CSV にして置く #}
SELECT *
FROM read_csv(
    'data/preschool/private_kindergarten.csv',
    header = true,
    filename = true,
    all_varchar = true
)
