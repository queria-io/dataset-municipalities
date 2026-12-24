{# main.py が書いたファイル。取得したままの形 #}

select * from read_parquet('build/observation_code.parquet')
