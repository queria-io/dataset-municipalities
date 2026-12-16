{# 地域子育て支援拠点の XLSX（市の HP のページ 1001133）。出張子育て広場の行も同じシートに入っている #}
SELECT *
FROM read_csv(
    'data/preschool/childcare_support.csv',
    header = true,
    filename = true,
    all_varchar = true
)
