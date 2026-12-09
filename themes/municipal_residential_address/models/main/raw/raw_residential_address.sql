{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}
{# main.py が全市区町村の ods から集めた行 #}

select * from read_parquet('build/residential_address.parquet')
