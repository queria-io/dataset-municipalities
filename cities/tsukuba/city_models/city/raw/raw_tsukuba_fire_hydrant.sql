{# 消防水利の CSV（市の HP のページ 1017656）。防火水槽と消火栓が別ファイルで、
   列も少し違う（防火水槽は容量、消火栓は管径を持つ）ので、列名で縦につなぐ #}
SELECT *
FROM read_csv(
    'data/fire_hydrant/*.csv',
    header = true,
    filename = true,
    all_varchar = true,
    union_by_name = true
)
