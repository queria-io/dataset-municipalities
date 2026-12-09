{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# main.py が全自治体の ods から集めた行 #}

select * from read_parquet('build/educational_institution.parquet')
