{# 配布ファイルによって先頭の 0 が落ちているので、つくば市の 6 桁のコードにそろっているかを確かめる #}
SELECT DISTINCT local_government_code
FROM {{ ref('mart_tsukuba_population_by_small_area') }}
WHERE local_government_code != '082201'
