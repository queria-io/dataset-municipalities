日野市が公開している自治体標準オープンデータセットのうち、全国共通の項目（models/ods。AED・公共施設・投票所など 22 項目）にない
防災行政無線設置一覧（emergency_radios）とゴミ集積所一覧（garbage_collection_places）を収録したもの。

日野市のオープンデータカタログは CKAN ではなく自前の CGI で、機械可読な一覧の出口が無い。
そのため取り込みは種別ごとの CSV の URL を直接持つ形にしてある（`hino_datasets.yml`）。

全国地方公共団体コード・所在地・緯度経度は、Queria の語彙の名前の列
（`local_government_code` / `full_address` / `latitude` / `longitude`）で持つ。

座標の扱いは 4 列で表す。`latitude` / `longitude` は原典の値をそのまま残し、地図に使える座標は
`geo_latitude` / `geo_longitude` に入れる。由来は `geo_source` を見る。

防災行政無線とゴミ集積所は、データセット定義書 B の施設・設備分離型で公開されていて、本体のファイルが
住所と座標を持たない。併走する施設情報ファイル（`132128_facility.csv`）を施設_ID で結合して補っている。

各テーブルのデータ時点は `as_of` 列と、`source_files` テーブルで確認できる。
テーブルの行数が少ないときは `source_files` の `status` と `row_count` を見ると、
原典がそうなのか取り込みで落ちたのかを切り分けられる。
