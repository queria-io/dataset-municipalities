{# scripts/build_notice_files.py が取得したファイルの記録 (_source.files)。_unit は全国地方公共団体コード #}

select * from {{ source('source', 'files') }}
