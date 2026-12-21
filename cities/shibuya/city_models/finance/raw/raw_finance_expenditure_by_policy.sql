{# 政策別の歳出決算額の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}

select *
from read_json(
    'data/arcgis/finance/expenditure_by_policy.ndjson',
    format='newline_delimited',
    columns={
        '全国地方公共団体コード': 'VARCHAR',
        '会計年度_西暦': 'VARCHAR',
        '会計年度_和暦': 'VARCHAR',
        '政策分野コード_渋谷区長期基本計画': 'VARCHAR',
        '政策分野_渋谷区長期基本計画': 'VARCHAR',
        '施策コード': 'VARCHAR',
        '政策': 'VARCHAR',
        '施策分類': 'VARCHAR',
        '会計区分': 'VARCHAR',
        '決算額_千円': 'VARCHAR',
        '決算額_円': 'VARCHAR',
        '主な事業等': 'VARCHAR',
        'ObjectId': 'BIGINT',
        '_arcgis_item': 'VARCHAR'
    }
)
