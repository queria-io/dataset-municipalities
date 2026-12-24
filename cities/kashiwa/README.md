# 柏市のデータセット（kashiwa）

柏市が公開している自治体標準オープンデータセットの判定（`ods`・`checks`・`notices`）は市区町村と同じ仕組みで作り、そのほかに柏市だけのテーブルを持ちます。

| スキーマ | 内容 |
| --- | --- |
| `stats` | 町丁別の世帯数と男女別人口（`town_population`）、町丁別・年齢 5 歳階級別の人口（`town_population_by_age`） |

`fetch.py` が `pipelines/` で元のファイルを `data/` に取得し、`city_models/` がテーブルにします。

dbt のモデルは、標準オープンデータの `town_population`（`ods` スキーマ）と名前が重ならないよう、`stats_town_population`・`stats_town_population_by_age`（raw・stg は `raw_stats_`・`stg_stats_` で始まる名前）で、公開されるテーブル名は `stats.town_population`・`stats.town_population_by_age` です。

## 出典とライセンス

- [住民基本台帳人口（大字町丁・男女別）](https://www.city.kashiwa.lg.jp/somukanzai/shiseijoho/jouhoukoukai/opendate/jyuuki_aza.html)。月末ごとの CSV（列は 年月日・住所コード・大字町丁・計・男・女・世帯数。住所コード 0 が全市の合計）
- [住民基本台帳人口（大字町丁・年齢(5歳階級)・男女別）](https://www.city.kashiwa.lg.jp/somukanzai/shiseijoho/jouhoukoukai/opendate/population.html)。3 月末と 9 月末の CSV（自治体標準オープンデータセット「地域・年齢別人口」に準拠。掲載ページのリンクは「4月」「10月」で、CSV の調査年月日はその前月末）

どちらのページのデータもオープンデータで、[柏市オープンデータ利用規約](https://www.city.kashiwa.lg.jp/documents/3758/kashiwashi_opendata_terms_of_service.pdf)により[クリエイティブ・コモンズ表示 4.0 国際ライセンス](https://creativecommons.org/licenses/by/4.0/deed.ja)（CC BY 4.0。商用利用ができ、出典の表示が条件）で利用できます。取得のたびに、2 つのページのオープンデータの表示と利用規約への案内、利用規約の PDF の「クリエイティブ・コモンズ・ライセンス表示4.0国際」「商用利用も可能です」の文を確かめ、無ければ止まります。

## 時点

- 掲載ページのリンクの月から時点を決め、CSV の日付が同じであることを確かめます
- `town_population` は、両方の CSV の時点を合わせた中から、各年の 1 月 1 日に最も近い時点（183 日以内。同じ近さなら早いほう）と最新の時点を選びます。`town_population_by_age` は、年齢別の CSV の時点から同じ決まりで選びます
- 最新の時点の月末の CSV の日付が掲載ページの月と違うときは、その CSV を使わず、次に新しい時点を最新にします（`population_points`）。2 つ続いて違うときは止まります
- 同時に 3 件まで、リクエストの間隔を 1 秒以上空けて取得し、5 回まで取り直します。時点の年が直近 2 年のファイルは毎回取得し直します。`source.ndjson`（`raw_stats_town_population_source`）に取り込んだファイルの URL を記録します
- 見出しが想定と違うとき、男女や年齢の和が合わないとき、月末の CSV の町丁の和が総数と合わないとき、町丁の名前が重複するときは止まります

## テーブル

- `town_population` は 1 行が 1 時点の全市の合計（`row_type = '市'`）か町丁（`町丁`）です。全市の行があるのは月末の CSV から作る時点だけです。町丁を足すときは `row_type = '町丁'` を使います
- `town_population_by_age` は 1 行が 1 時点の 1 町丁の総数か年齢階級です。年齢ごとに足すときは `age_group <> '総数'` にします
- 年齢別の CSV は、世帯数が 1〜3 の大字・町丁を原則として秘匿し、すべての値を 0 にしています。原典のまま取り込むので、この CSV から作る時点の町丁の和は、全市の人口より小さくなります。月末の CSV には秘匿の記載がなく、世帯の少ない町丁にも値があります
- 外国人を含むかは、オープンデータのページと CSV に記載がありません。[大字町丁別の統計のページ](https://www.city.kashiwa.lg.jp/somukanzai/shiseijoho/toukei/jinko/daichooaza.html)（月末の CSV の元）は、平成 24 年 8 月以降は外国人登録者を含むと記載しています。年齢別の CSV については未確認です

## 原典の誤りと、直した点

時点と対象を限った表（`pipelines/town_population.py`）に持ちます。対象が原典から消えたり、値が直ったりしたときは止まります。

- 令和 3 年 12 月末の月末の CSV: 年月日の列が `2022-12-31` です。全市の世帯数・人口・男・女は[大字町丁別の統計のページ](https://www.city.kashiwa.lg.jp/somukanzai/shiseijoho/toukei/jinko/daichooaza.html)の令和 3 年 12 月末の表と一致し、`as_of_date` は 2021-12-31 にします（`DATE_TYPOS`）
- 2020 年 3 月末の年齢別の CSV: 43 町丁は、人口があるのに世帯数が 0 です。`household_total` を NULL にします（`AGE_HOUSEHOLDS_MISSING`）。人口は取り込みます
