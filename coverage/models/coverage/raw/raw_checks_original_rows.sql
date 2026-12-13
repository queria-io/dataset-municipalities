{# main.py が書いたファイル。取得したままの形 #}

select * from read_parquet('build/checks_original_rows.parquet')
