{# scripts/build_city.py が書く、判定したファイルの先頭の行。取得したままの形 #}

select * from read_parquet('build/checks_original_rows.parquet')
