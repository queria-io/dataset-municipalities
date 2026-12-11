# 市区町村のオープンデータ

都道府県・市区町村が公開している自治体標準オープンデータセットを、自治体ごとのデータセットにまとめるリポジトリです。公開されたファイルを定義書と照らして判定し、定義書との違いをラベルで記録します。Queria が直せる違いは直したテーブルも作ります。

データセットは市区町村ごとに 1 つ（`cities/<データセット>`）、都道府県ごとに 1 つ（`prefectures/<データセット>`）、項目ごとに全市区町村の行をまとめたテーマのデータセット（`themes/<データセット>`、`municipal_aed` など）、全市区町村の判定の結果を集めた `open_data_coverage`（`coverage/`）、全市区町村の公式サイトの入札・プロポーザル・補助金を集めた `municipal_notices`（`notices/`）です。今は都道府県や地域のカタログに項目のファイルがある市区町村と、自治体標準オープンデータセットのうち定義書のある 22 項目（`items/items.yml`、AED設置箇所一覧・指定緊急避難場所一覧・地域・年齢別人口など）と地番参考図を扱います。カタログでは項目の語でタイトルを探すほか、CKAN では定義書の名前の付け方（`<団体コード>_<項目>.csv`）のファイルも探します。

## 構成

| パス | 内容 |
| --- | --- |
| `names.csv` | 全国の都道府県・市区町村と、そのデータセットの名前。`scripts/names.py` が書く。一度付けた名前は変えない |
| `names_manual.csv` | 規則では決まらない名前、前から使っている名前 |
| `municipalities.csv` | データセットを作る都道府県・市区町村と、ファイルを探すカタログの場所。`scripts/targets.py` が追加する。都道府県は局ごとに組織が分かれるので、組織を `|` で区切って並べる（組織の名前に空白を含むカタログがあるため） |
| `portals.csv` | 探すカタログ。組織が属する都道府県か、1 団体だけのカタログならその全国地方公共団体コード。CKAN・DataEye・SHIRASAGI・ArcGIS Hub を読む。自前の HP のページは `site+<URL>` と書き、そのページと下のページのリンクから CSV・Excel を探す。GitHub の実行環境からの接続を断るカタログは `runner` に `local` と書く（その市区町村は Apply の組から外れる）。都道府県のカタログで、名前に都道府県が付かない課の組織の id が決まった文字で始まるときは、それを `own` に書く（山梨県の `ymns_`） |
| `catalogs.csv` | 全国の都道府県・市区町村のオープンデータのページとカタログの一覧。種類（`ckan`・`dataeye`・`shirasagi`・`arcgis`・自前の HP の `site`・`other`・開けなかった `unreachable`）、URL、ページの題名、見つけた元。`scripts/catalogs.py` が書く |
| `items/items.yml` | 項目。カタログで探す語と、判定に使う列 |
| `items/<項目>.columns.csv` | 定義書の列（デジタル庁 データセット定義書 A・B・C）。`scripts/definitions.py` が定義書の Excel から作る |
| `items/aliases.yml` | 前の定義書の列名と今の列名の対応 |
| `labels.yml` | 定義書との違いのラベル。コード、固定の文言、直せるか、4 要件のどれか |
| `municipalities/` | カタログの検索、ファイルの読み込み、判定と直す処理 |
| `models/` | 市区町村のデータセットのモデル。全市区町村で同じものを使う |
| `cities/<データセット>/` | 市区町村ごとの dbt の設定と説明。`scripts/generate.py` が書く |
| `prefectures/<データセット>/` | 都道府県ごとの dbt の設定と説明。中身は市区町村と同じ形で、`scripts/generate.py` が書く |
| `cities/<データセット>/city_models/` ほか | 項目のほかに、その市区町村だけのテーブルを持つときのモデル。`fetch.py` が元のファイルを `data/` に取得し、`macros/`・`tests/` を使い、`city.yml` の説明・出典を `tabledoc.yml` に足す。この 5 つは手で書く |
| `themes/<データセット>/` | テーマのデータセットの dbt の設定、モデル、説明。`scripts/generate.py` が `items/items.yml` の `dataset` から書く |
| `coverage/` | open_data_coverage のビルド、モデル、説明 |
| `notices/` | municipal_notices のビルド、モデル、説明。`scripts/build_notices.py` が official_sites の公式サイトを巡回する |
| `scripts/build_city.py` | 市区町村のデータセットを作る（`cities/<データセット>/main.py` が呼ぶ） |
| `scripts/catalogs.py` | デジタル庁の「オープンデータ取組済自治体一覧」のサイト URL から、オープンデータのページとカタログを探して `catalogs.csv` を書く。URL が無いか開けない団体は、公式サイトのトップページ、その分類のページ、よくあるパス、サイトマップの順に探す |
| `scripts/build_theme.py` | テーマのデータセットを作る（`themes/<データセット>/main.py` が呼ぶ）。全市区町村のデータセットの `ods.<項目>` を集める |
| `scripts/generate.py` | `municipalities.csv`・`names.csv` と `items/` から `models/ods`・`cities/`・`themes/` を書く |
| `scripts/covers.py` | 市区町村のデータセットのカードの絵（`cities/<データセット>/cover.png`）を、国土数値情報の行政区域の形で描く。市章は使わない。描いたあとに `scripts/generate.py` を流すと `tabledoc.yml` の `image` が指す |
| `scripts/groups.py` | Apply が作る市区町村を 50 ずつの組に分ける。`runner=local` のカタログの市区町村と、国内で個別に定期実行するデータセットは外す |
| `scripts/names.py` | 公式サイトのドメインからデータセットの名前を決め、`names.csv` を書く |
| `scripts/targets.py` | `portals.csv` のカタログで項目が 1 つ以上見つかる市区町村を `municipalities.csv` に追加する。カタログに無い市区町村は、`catalogs.csv` の自前の HP のオープンデータのページ（`site`）から探す。`--prefectures` を付けると都道府県だけを追加し、都道府県が複数のカタログにあるときは項目が最も多く見つかるカタログを使う |
| `municipalities/site.py` | 自治体のサイトの読み方。robots.txt に従い、同じサイトへは 2 秒に 1 回だけ要求する。`scripts/catalogs.py`・自前の HP のカタログの読み手（`catalog.py` の `site`）・入札などの巡回が使う。同じページを何度も読む処理は呼び手がキャッシュし、待ち時間はネットワークに出るときだけかかる |
| `municipalities/notices.py` | 公式サイトの入札・プロポーザル・補助金のページを集める巡回と、キーワードの規則による分類 |
| `scripts/notices.py` | 公式サイトの一覧から上の巡回を実行し、`notices.csv`（1 行が 1 件）と `crawls.csv`（1 行が 1 市区町村）を書く。`uv run python scripts/notices.py official_sites.csv out/ [団体コード ...]` |

データセットの名前は、公式サイトのドメインの city・town・vill の次の語です（`www.city.kurume.fukuoka.jp` なら `kurume`）。都道府県は `pref_` に都道府県名のローマ字を付けます（`pref_tokyo`・`pref_chiba`）。2 つの都道府県で重なる名前は都道府県を前に付け（`tokyo_fuchu`）、同じ都道府県の中でも重なるときは city・town・vill を後ろに付けます（`hiroshima_fuchu_city`）。

都道府県が自ら公開したファイル（組織の名前が「東京都福祉局」のように都道府県名で始まるもの）は、都道府県のデータセットで判定します。段階はファイルを公開した自治体ごとに決め、都道府県のファイルで市区町村の段階は変えません。都道府県が市区町村ごとに分けて公開したファイル（東京都23区の地番参考図など）は、`items/items.yml` の `sources` で各市区町村のデータセットに入れ、都道府県のデータセットには入れません。カタログで組織が自治体と対応しないものは対象にしません。前から別のリポジトリで作っている市区町村は `names_manual.csv` の `elsewhere` に 1 を書き、対象から外します。

カタログを追加するときは、`catalogs.csv` で見つかったカタログを `portals.csv` に書きます。

市区町村を追加するときは、`uv run python scripts/targets.py`（都道府県は `--prefectures` を付ける）と `uv run python scripts/generate.py` を実行し、Queria にデータセットを作ります。

## 判定の段階

| 段階 | 条件 |
| --- | --- |
| 0 | カタログに項目のファイルが無い |
| 1 | レコードの単位・項目の統一に定義書と違う箇所がある |
| 2 | 定義書どおりで、共通コード（団体コード・緯度経度など）だけが定義書と違う |
| 3 | 定義書どおりで、共通コードも埋まっている |

段階は公開されたファイルで決めます。Queria が直したテーブルでは段階を変えません。最終更新から 1 年以上たったファイルには `stale` を付けますが、段階は下げません。

## ビルド

```bash
uv sync
git clone https://github.com/queria-io/dataset-shared.git shared
(cd cities/otsu && ../../shared/scripts/build-fdl.sh)   # 大津市のデータセット
(cd coverage && ../shared/scripts/build-fdl.sh)          # open_data_coverage
uv run pytest
```

Sync（`.github/workflows/sync.yml`）は毎月 2 日と main への push で、都道府県・市区町村のデータセットを 50 ずつの組にして作り、最後にテーマのデータセットと open_data_coverage を作ります。open_data_coverage の `municipality` は全国の都道府県・市区町村を持ち（`level` が `prefecture` か `municipality`）、データセットの無い自治体は段階 0 になります。

`items/items.yml` に登録した地番図の配布ファイルを取得・処理できない場合や、処理結果が 0 件の場合は、その自治体のビルドを停止します。公開済みの地番図は、次にビルドと公開が成功するまで参照できます。

地番参考図の公式配布元と原典の利用条件は、[自治体別の提供元一覧](themes/municipal_chiban/README.md#自治体別の提供元と利用条件) で自治体コードから確認できます。

自治体一覧やカタログ情報だけを更新する場合は、`coverage/` で `COVERAGE_REUSE_PUBLISHED_CHECKS=1 ../shared/scripts/build-fdl.sh` を実行します。直前のバージョンから判定結果と日付を引き継ぎます。引き継げる判定表が無いとビルドは停止します。

住居表示は、市区町村の `ods.residential_address` を、地番図と同じ `scripts/build_theme.py` で `municipal_residential_address.ods.residential_address` に集約します。公開条件を確認した市区町村を `items/items.yml` の `city_codes` に登録します。全国版は、利用した市区町村データセットの名前と公開バージョンを各行に記録します。

中野区と住居表示の全国版は、国内の Mac で `uv run python scripts/refresh_nakano_address.py` を実行して更新します。中野区の公開版を読み戻してから、同じ版を指定して全国版を作り、その版が全国版に入ったことを確認します。

### 住居表示と土地の地番の対照表

市別の `ods.land_number_crosswalk` に自治体が公表した対応を収録します。住居表示と地番の列は原表の表記を保持します。地番が空欄の行や、一つの住居表示に複数の地番が対応する行も残します。地番は原表が記録した時点の値です。現在の登記や、敷地に含まれる筆の全件を示すものではありません。

| 配布元 | 基準日 | 収録行 | 地番の意味 |
| --- | --- | ---: | --- |
| [亀山市](https://data.bodik.jp/dataset/242101_jukyobango_tochichiban) | 2025-09-16 | 5,031 | 原表の旧町名と旧番号 |
| [島田市](https://opendata.pref.shizuoka.jp/dataset/8824.html) | 2021-12-09 | 6,729 | 住居表示実施前の番地、または住居番号を設定した時点の代表地番 |
| [焼津市](https://opendata.pref.shizuoka.jp/dataset/11065.html) | 2026-04-14 | 11,201 | 住居表示実施前の地番。原表の区分「住」に該当する行 |
| [岩国市](https://yamaguchi-opendata.jp/ckan/dataset/35208_jukyo_hyoji_new_old) | 2026-03-26・2026-06-30 | 35,860 | 旧岩国市と由宇地域の住居表示実施前の地番 |
| [久留米市](https://data.bodik.jp/dataset/402036_0000800_00014) | 2020-01 | 18,939 | 住居表示実施前の地番。旧住所と新表示の原文を保持し、形式が明確な行は町名と番号に分けます |
| [静岡市](https://opendata.pref.shizuoka.jp/dataset/12334.html) | 各行の実施日 | 121,493 | 葵区・駿河区・清水区の住居表示実施前の地番 |

亀山市と久留米市の取得には、元の自治体カタログを参照する公開リレーを使います。取得ファイルは検証時の SHA-256 で照合します。

焼津市の区分は、市の[住居表示実施地区一覧](https://www.city.yaizu.lg.jp/life/hikkoshi/addressing-system.html#lists)と照合しました。例えば東小川一丁目は、一覧で住居表示を実施した1〜5番街区が原表の「住」、6番街区が「区」です。区画整理の行と摘要欄は原表のまま参照できます。

市区町村のデータセットのテーブル:

| テーブル | 1 行の単位 |
| --- | --- |
| `ods.<項目>` | 直したあとの施設などの 1 件。定義書の列（`standard_tables` なので日本語のまま）、`source_url`（出典 URL）、`corrections`（その行で直した箇所のラベル）。地番参考図は `ods.parcel_numbers` |
| `checks.source` | 項目ごとに判定したファイル |
| `checks.issue` | ファイルの定義書との違い 1 件 |
| `checks.coverage` | 項目ごとの段階 |

open_data_coverage は、`coverage` スキーマに `coverages`（市区町村×項目の段階）、`issues`、`sources`、`labels`、`items`、`municipalities` と、項目ごとに全市区町村の行をまとめたテーブルを持ちます。

`coverage.directory` は全国の自治体名、デジタル庁の一覧への登録情報、掲載サイトを持ちます。自治体名は `names.csv`、掲載サイトは `catalogs.csv` と `coverage/reference/directory.json` を読みます。登録情報の出典と基準日は同 JSON に記録しています。

`coverage.catalog_items` は自治体標準オープンデータセットの31項目、`coverage.catalog_item_discovery` は各カタログのデータセット名にキーワードが含まれていた項目を持ちます。行があり項目番号が空なら、調査できた範囲で名前が合うデータセットがなかったことを示します。未測定の市区町村には行がありません。定義書との照合には従来の `coverage.coverages` を使います。

月次の Apply と手動実行ではカタログの調査を更新します。カタログを取得できなかった市区町村や、取得したデータセットを団体に対応付けられなかった市区町村は、前回の測定結果と測定日を引き継ぎます。初回集計の基準日と測定方法は `coverage/reference/catalog-discovery.json` に記録しています。


入間市の地番参考図は、[入間市 地番図情報](https://opendata.pref.saitama.lg.jp/datasets/3366)を Queria が加工したものです。2026年12月10日に公式ZIPの境界線361,387本、地番注記116,893本を検証しました。境界線を閉じてできた116,295面から、未閉合の線が内部になく、線で表した注記全体が収まり、町字・数字地番が一意に対応する105,255筆を収録します。法務省の公開図との位置・地番の対応を確認できなかった5筆は収録対象外です。

原典の座標は法務省の測量成果との比較でJGD2000平面直角第IX系に整合しました。Queria は国土地理院「平成23年（2011年）東北地方太平洋沖地震」の補正パラメータ Ver.4.0.0 を使い、JGD2011へ補正してから経緯度に変換しました。収録対象のうち法務省の測量成果と町字・地番が双方一意に対応する4,369筆は、法務省の代表点が全件で対応する筆の内側でした。2026年地価公示23地点と地価調査12地点も、地番で対応付けた筆の内側でした。[国土地理院の補正パラメータ](https://www.gsi.go.jp/sokuchikijun/sokuchikijun41012.html) [法務省 登記所備付地図データ（入間市）](https://www.geospatial.jp/ckan/dataset/aigid-moj-11225) [地価公示](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L01-2026.html) [地価調査](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L02-2026.html)

宇部市の地番参考図は、[宇部市 地番図データ（2026年1月1日時点）](https://yamaguchi-opendata.jp/ckan/dataset/352021_ube_chibanzu1)を Queria が加工したものです。2026年12月10日に288,161筆を検証しました。同梱の大字小字コード表の7,478組を使い、大字・小字の両コードから名称を特定しました。数字地番のうち両コードが空欄の106筆、復号できない3筆、プラス記号で複数地番を示す138筆、その他の数字地番形式に合わない42,107筆は収録対象外です。有効な形状に補正できた49筆を含め、町字・地番・形状が同じ24行を除いた245,783行を収録します。

三郷市の地番参考図は、[三郷市の地番図データ（2026年1月1日時点）](https://opendata.pref.saitama.lg.jp/datasets/3737)を Queria が加工したものです。[埼玉県オープンデータポータルサイト利用規約](https://opendata.pref.saitama.lg.jp/pages/terms)に基づき掲載します。

2026年12月10日に公式 ZIP の88,051筆を検証しました。地番注記の位置を表示角度に沿って2 m、大字名の位置を南へ4 m補正すると、地番と大字名の引出し線の末端にそれぞれ全14,722本と42本が一致しました。引出し線がある場合は反対側の端点で対応する筆界・大字界を特定し、それ以外は補正後の注記位置で特定しました。町字と数字地番が一意で、有効な筆界を持つ85,668筆を収録しました。地価公示で単一地番を照合できた22地点は全件が対応する筆の内側でした。[国土交通省 地価公示データ（2026年）](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L01-2026.html)

須坂市の地番参考図は、須坂市がCC BY 4.0で公開する[2026年1月1日時点の地番参考図](https://www.city.suzaka.nagano.jp/soshiki/1021/1572.html)を Queria が加工したものです。2026年12月10日に原典142,885形状を検証しました。市の大字コードごとの数字地番と[デジタル庁のアドレス・ベース・レジストリ](https://dataset.address-br.digital.go.jp/)の町字ごとの数字地番を照合し、49コードに町字名を付けました。対応を決めるために使った地番以外で比較したところ、49町字とも数字地番集合の一致率（共通集合÷和集合）は96.6〜100%でした。地番と形状は市の原典に基づきます。[ABRの利用規約](https://www.digital.go.jp/policies/base_registry_address_tos) [ABR地番マスターの原典である法務省の登記所備付地図データ](https://front.geospatial.jp/moj-chizu-xml-readme/)

数字地番129,798行とカタカナの枝番を含む5,282行の計135,080行を収録します。形状は原典記載のJGD2011平面直角第VIII系から変換し、経緯度を小数第10位まで出力します。同じ町字・地番で形状の異なる行は保持しています。

奈良市の地番参考図は、奈良市の「地番図オープンデータ」（CC BY 2.1 JP）を国土交通省が試作データに変換し、Queria が列と座標形式をそろえたものです。 [奈良市の原典](https://www.city.nara.lg.jp/soshiki/14/104605.html) [原典のライセンス](https://creativecommons.org/licenses/by/2.1/jp/) [国土交通省の変換版](https://www.mlit.go.jp/tochi_fudousan_kensetsugyo/tochi_fudousan_kensetsugyo_tk17_000001_00063.html)

2026年12月10日に国土交通省の配布ファイル415,474件を検証しました。取り込み対象の地番付き397,699件は、変換版の原座標でも、経緯度への変換直後でも全件有効でした。WKT の経緯度を小数第7位に丸めると36件が無効になり、第8位では別の4件、第9位では別の1件が無効になりました。小数第10位まで保持する設定に変更し、同じ397,699件で町字・地番・形状の欠損と無効形状が0件であることを確認しました。

江別市の地番参考図は、江別市が公開する2026年1月1日時点の「江別市地番図」（CC BY 4.0）を Queria が加工したものです。筆ポリゴンの町字と地番を共通の列にそろえ、形状を経緯度に変換しています。自己接触のある輪郭のうち、境界と面積を保てるものは外側と内側のリングに分け、補正した行にラベルを付けています。 [配布元](https://www.city.ebetsu.hokkaido.jp/soshiki/soumu/98250.html) [江別市の利用規約](https://www.city.ebetsu.hokkaido.jp/uploaded/attachment/54296.pdf) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

たつの市の地番参考図は、たつの市が公開する2025年1月1日時点の地番参考図（CC BY 4.0）を Queria が加工したものです。同梱の定義書には「日本測地系」とあります。アドレス・ベース・レジストリの同じ地番の点と地価公示・地価調査の座標で確認した結果に基づき、収録時は世界測地系の平面直角座標系第V系（EPSG:6673）として経緯度に変換します。 [たつの市の配布元](https://www.city.tatsuno.lg.jp/soshiki/1005/gyomu/3/3/10742.html)

苫小牧市が公開する2026年1月1日時点の地番参考図と大字コード表を、北海道オープンデータポータルサイトの利用規約（CC BY 4.0）に基づき Queria が加工しました。2026年12月10日に筆界133,175形状を検証し、道路・水路などの数字地番を持たない792件を除いて132,383行を収録しました。大字3桁・小字2桁を連結して町字名を付けました。町字と地番が同じでも形状が異なる行は保持しています。[苫小牧市の配布元](https://www.harp.lg.jp/opendata/dataset/2084.html) [北海道オープンデータポータルサイト利用規約](https://www.harp.lg.jp/opendata/terms.html)

筆界データのPRJは空です。法務省の登記所備付地図から取った代表点と町字・地番で一意に照合できた90,661組のうち、世界測地系の平面直角第XII系を使うと88,960組が対応する筆から5 m以内に入りました。この結果に基づいて第XII系から経緯度に変換し、小数第8位まで保持します。自己接触のある6形状は境界と面積を保って補正し、出力後に空の形状や無効な形状がないことを確認しました。

龍ケ崎市の[公式地番図と字コード表](https://www.city.ryugasaki.ibaraki.jp/kurashi/zeikin/koteishisan/chibanzu/zeimu0626.html)は、[龍ケ崎市オープンデータ利用規約](https://www.city.ryugasaki.ibaraki.jp/shisei/tokei/open-data/index.files/open-data_kiyaku.pdf)（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)）に基づき Queria が加工しました。2026年1月1日時点の筆界線294,009本から面を作り、形状・町字・数字地番が一意に決まる98,198筆を収録します。地番点に大字・小字コードが分かれて収録されるため、市の[字コード表PDF](https://www.city.ryugasaki.ibaraki.jp/kurashi/zeikin/koteishisan/chibanzu/zeimu0626.files/azakoaza.pdf)の分割欄から町字名を転記しました。[字コード表の転記と参照行](items/ryugasaki-town-codes.csv)

法務省の登記所備付地図に由来するアドレス・ベース・レジストリの代表点を位置と数字地番で照合しました。独立照合できた760組のコードのうち、大字名が異なった2組の12筆は収録対象外です。小字は市の字コード表に基づきます。JGD2011の平面直角第IX系から経緯度へ変換し、小数第8位まで保持しました。

七戸町の[筆界](https://www2.wagmap.jp/shichinohe/OpenDataDetail?lid=510&mids=50)は、[CC BY 2.1 日本の利用許諾](https://www2.wagmap.jp/shichinohe/OpenDataAgreement)に基づき Queria が加工しました。配布データ81,134形状のうち、小字と数字地番がある77,851行を収録します。配布元での最終更新日は2024年2月16日です。SHPの経緯度は同じ配布元のKMLと照合し、小数第10位まで保持します。

茨城県境町の[地番図](https://www.town.ibaraki-sakai.lg.jp/page/page002514.html)は、[CC BY 4.0の利用規約](https://www.town.ibaraki-sakai.lg.jp/data/doc/1785399333_doc_9_0.pdf)に基づき Queria が加工しました。同梱の字コード表を使い、数字地番58,607形状から町字を確認できない1形状を除いた58,606行を収録します。境界と面積を維持できる自己接触8形状を補正しました。

岸和田市の[2026年度の地番図](https://www.city.kishiwada.lg.jp/page/16-tochi-chibankrnnsakuichiranhyou.html)は、[CC BY 4.0の利用規約](https://odcs.bodik.jp/272027/tos/)に基づき Queria が加工しました。原典178,575形状から、地番として確認できなかった `99991` の11形状と数字地番に合わない5形状を除いた178,559行を収録します。市の町名コード表で名称を付け、JGD2000平面直角第VI系から経緯度に変換しました。

室蘭市の地番参考図は、室蘭市が公共データ利用規約1.0で公開する「地番図2024」（2024年1月1日時点）の土地筆界を、Queria が加工したものです。地番と枝番をつなぎ、地番の代わりに道路や河川などの名称が付いた区画を除いて、形状を経緯度に変換しています。 [室蘭市の配布元](https://www.harp.lg.jp/opendata/dataset/180.html) [公共データ利用規約1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0)

魚津市の地番参考図は、魚津市が公開する令和8年1月1日時点の地番参考図を、Queria が列と座標形式をそろえたものです。自己交差する輪郭のうち、境界線と面積を維持できるものは外側と内側のリングに分け、補正した行にラベルを付けています。利用には公共データ利用規約1.0と市の利用条件が適用されます。 [魚津市の配布ページ・利用条件](https://www.city.uozu.toyama.jp/guide/svGuideDtl.aspx?servno=27403)

熊本市の地番参考図は、熊本市の「地番参考図」（2026年1月1日時点、[公共データ利用規約1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0)）を加工したものです。区名と町字名、本番と枝番をそれぞれ連結して、座標を経緯度に変換しています。地番欄に含まれる記号は、Queria の通常の表記正規化を適用したうえで残します。 [原典](https://data.bodik.jp/dataset/040001_chibansankouzu)

善通寺市の[地番図（2026年1月1日時点）](https://opendata.pref.kagawa.lg.jp/dataset/701.html)を、[香川県オープンデータカタログサイト利用規約](https://opendata.pref.kagawa.lg.jp/privacy.html)（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)）に基づいて Queria が加工しました。公式ZIPの筆界69,999形状のうち、地番属性がある53,724筆を収録します。記号付きの72筆と枝番が空欄の「496--2」は、市の地番点と照合し、原典の地番表記を保持しました。

大字名と小字名を「字」でつなぎ、本番・枝番・孫番を地番にしました。JGD2000平面直角第IV系から経緯度に変換し、境界と面積を保てた輪郭の自己接触1筆を補正しました。

福山市の地番参考図は、福山市がクリエイティブ・コモンズ表示で公開する2026年1月1日時点の「福山市地番図データ」を Queria が加工したものです。2026年12月9日の検証では、平面直角座標第III系から経緯度に変換し、WKTを小数点以下10桁で保存することで、丸めによる無効形状35件が解消しました。境界と面積を保てる6件を補正しました。町字の欠損2件は、国土交通省が公開する前年の地番図の変換データで地番と形状が完全に一致する筆から補いました。地番のない区画を除く728,530件を取り込みます。町字・地番・形状の欠損と出力の無効形状は0件です。 [福山市の配布元](https://data.city.fukuyama.hiroshima.jp/dataset/digital_numbers_map) [福山市の利用規約](https://data.city.fukuyama.hiroshima.jp/terms)

名古屋市の地番参考図は、市がCC BY 4.0で公開する2026年1月1日時点のデータを加工したものです。全16区の従前地の筆ポリゴンを対象に、市の町丁コード変換表で町字名を補っています。地番が付いていない区画と無地番地に付く内部管理番号を除き、形状を経緯度に変換しています。 [名古屋市の配布元・同梱の利用上の注意](https://data.bodik.jp/dataset/231002_0703030000_chibansankouzu) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

秩父市の地番参考図は、秩父市が公共データ利用規約1.0で公開する「土地筆界」と「大字界」を大字コードで結合し、Queria が列と座標形式をそろえたものです。自己接触のある輪郭は、境界線と面積を保てる場合に外側と内側のリングへ分け、補正した行にラベルを付けています。経緯度の出力は小数点以下8桁です。 [秩父市の配布ページ](https://opendata.pref.saitama.lg.jp/datasets/3529) [利用規約](https://opendata.pref.saitama.lg.jp/pages/terms)

足利市の地番参考図の出典は、足利市の「固定資産土地」（2026年1月1日時点、公共データ利用規約1.0）です。Queria が `大字名称` を町字、`地番` を地番に対応させ、JGD2011 平面直角第IX系の形状を経緯度に変換しました。 [足利市の配布元](https://www.city.ashikaga.tochigi.jp/living/000016/000121/000536/p008510.html) [公共データ利用規約1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0) [足利市の利用規約](https://www.city.ashikaga.tochigi.jp/goverment/000082/000456/000841/index.html)

2026年12月10日に公式 ZIP の192,769形状を検証しました。地番付きの188,434件は、変換直後にはすべて有効でした。経緯度を小数第7位に丸めると、名草下町3888-7の筆は約4.8 mm離れた外周の頂点が重なり、輪郭が自己接触します。経緯度を小数第8位まで出力する設定に変更し、同じ188,434件で町字・地番・形状の欠損と無効形状が0件であることを確認しました。

東近江市の地番参考図は、市が CC BY 4.0 で公開する2026年1月1日時点のデータを加工したものです。筆ポリゴンの `CHIBAN` を大字コードと地番に分け、同梱の大字コード表から町字名を取得しています。コードの先頭のゼロを残し、JGD2000 平面直角第VI系（EPSG:2448）の形状を経緯度に変換します。 [市の配布元](https://www.city.higashiomi.shiga.jp/kurashi_tetsuzuki/zeikin/1001802/1011659.html) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

2026年12月10日に公式 ZIP の筆ポリゴン265,014件を検証しました。元の輪郭が自己接触していた1件は境界線と面積を保って補正しました。大字界と筆界未定の点は別レイヤーです。出力する265,014件の町字・地番・形状の欠損と無効形状は0件です。同じ町字・地番に複数の形状がある884組と、コード表の町字名称が `999` の3形状は配布元の値を保持しています。

町田市の地番参考図は、市が CC BY 4.0 で公開する2026年1月1日時点の「固定資産税（土地）地籍図」を加工したものです。`NAME` を町字、`CHIBAN` を地番として取り込みます。公開ファイルには座標系定義がないため、法務省の公共座標の筆と地価公示の標準地で、世界測地系の第IX系との整合を確認しました。JGD2000 と JGD2011 はこの照合では区別できず、取り込みには EPSG:6677 を指定します。 [町田市の配布元](https://www.city.machida.tokyo.jp/shisei/opendata/chizujoho/chisekizu.html) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

2026年12月10日に、市の273,130形状を検証しました。地番に数字を含まない8,713件を除き、264,417件を取り込みます。経緯度を小数第10位まで出力し、丸めによる無効形状を避けます。元の輪郭が自己接触していた19件は、境界線と面積を保ったまま補正しました。出力の町字・地番・形状の欠損と無効形状はいずれも0件でした。

小平市の地番参考図は、小平市の「固定資産税地番図」（2026年1月1日時点、CC BY 4.0）を加工したものです。固定資産土地レイヤーに大字名を補い、評価分割番を除いた地番と経緯度の形状にそろえています。[原典](https://www.city.kodaira.tokyo.jp/kurashi/111/111978.html) [利用規約](https://www.city.kodaira.tokyo.jp/kurashi/104/104046.html)

東京都の地番参考データは、東京都がCC BY 4.0で公開する2026年1月1日時点の地番参考データを加工したものです。WKTの小数桁を10桁にすることで、丸めで生じる自己交差や頂点の重なりを解消した区があります。原典で輪郭が自己接触している区画は、境界と面積を保てる場合に限ってリングを分け、補正ラベルを付けています。 [東京都の配布元](https://catalog.data.metro.tokyo.lg.jp/dataset/t000005d0000000016) [利用上の注意](https://data.storage.data.metro.tokyo.lg.jp/syuzei/chuui.pdf) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

音更町の地番参考図は、町がCC BYで公開する2026年1月1日時点の地番図（89,305形状）をQueriaが加工したものです。無地番管理番号の本番 `9999` が付いた4,484件と、正の本番がない16件を除き、84,805件を取り込みます。配布ZIPには座標系定義がないため、町公開の地積測量図と同じ筆の全7頂点が一致した世界測地系の第XIII系（EPSG:6681）で変換します。輪郭を保てる9件の自己接触と12件の輪郭の入れ子を補正し、補正した行にラベルを付けています。 [音更町の配布元](https://www.harp.lg.jp/opendata/dataset/2035.html) [音更町の地積測量図](https://www.town.otofuke.hokkaido.jp/files/00005800/00005800/setsumeisyo3-1.pdf#page=5) [無地番管理番号の標準仕様](https://recpas.or.jp/new/jigyo/report_web/pdf/H.12/h12genkyo_shiyou.pdf#page=43)

神栖市の地番参考図は、市がCC BY 4.0で公開する2026年1月1日時点の地番図を加工したものです。大字と小字を保持し、丁目は区切りなし、それ以外の小字は「字」を挟んで表記しています。地番欄に数字が入る136,179件を対象に、経緯度への変換で細い筆界がつぶれないよう小数点以下10桁で出力します。 [神栖市の配布元・利用条件](https://www.city.kamisu.ibaraki.jp/opendata/1003203/1014174.html)

前橋市の地番参考図は、市がCC BY 4.0で公開する2026年1月1日時点の地籍図を加工したものです。筆と表示地番は共通の地番キーで、大字ポリゴンの町名は町コードで照合しました。数字を含む表示地番の433,447形状を対象に、経緯度を小数点以下10桁で出力しています。 [前橋市の配布元](https://data.bodik.jp/dataset/102016_tisekizu)

利根町の地番参考図は、利根町が公開する2026年1月1日時点の「地番図」（CC BY 4.0）を Queria が加工したものです。筆界ポリゴンのうち、地番欄に数字を含まない「道」「N」「不明」の11件を除き、形状を経緯度に変換しています。自己接触のある輪郭のうち、境界と面積を保てるものを外側と内側のリングに分け、補正した行にラベルを付けています。 [配布元](https://www.town.tone.ibaraki.jp/opendata.php?code=19&mode=detail) [利根町の利用規約](https://www.town.tone.ibaraki.jp/opendata.php?mode=kiyaku) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

矢吹町の[2026年1月1日時点のGIS地番図](https://www.town.yabuki.fukushima.jp/opendata.php?mode=detail&code=40)は、[CC BY 2.1 日本](https://creativecommons.org/licenses/by/2.1/jp/)に基づき Queria が加工しました。原典66,847形状から、地番欄が「道」の1件、原典で無効で補正できなかった576件、原典が有効で座標変換後に無効となった50件を除き、66,220筆を収録します。境界と面積を保てる自己接触9件を補正しました。原典が無効で座標変換後に有効に見える29件は、原典で無効な576件に含まれます。

鹿嶋市の地番参考図は、鹿嶋市の「地番現況図」（CC BY 4.0）を加工したものです。地番点を、その点を内部に含む筆界に一対一で結合し、同梱のコード表で町字名を補っています。市の配布ページは2026年10月1日現在と記載しています。同梱の定義書には2026年1月1日と記載があり、データの基準日は確定していません。[配布元・利用規約](https://www.city.kashima.ibaraki.jp/site/opendate/94184.html)

城陽市の地番参考図は、2026年1月1日時点の固定資産税地番図を加工したものです。市の字名称一覧表から町字名を付け、地番の途中に空欄があるときは市の地番概要図に合わせてハイフンを残しています。町字や地番を特定できない区画を除いた74,272筆を収録し、輪郭と面積を保てる10筆の自己接触を補正しました。配布ZIPに座標系定義がないため、地価公示17地点が同じ町字・地番の筆内に入ることを確認した世界測地系平面直角第VI系で経緯度へ変換しました。 [地番図と字名称一覧表](https://data.bodik.jp/dataset/262072_koteishisanzeichibanzu) [城陽市の利用規約](https://odcs.bodik.jp/262072/tos/) [令和8年地価公示](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L01-2026.html)

長岡京市の地番参考図は、2026年1月1日時点の筆面に市の字コード表の名称を付けています。長狭物などの区画と町字名が特定できない区画を取り込み対象から除きます。 [長岡京市の配布と利用条件](https://www.city.nagaokakyo.lg.jp/0000012991.html)

磐田市の地番参考図は、2026年1月1日時点の地番図と同梱大字界を加工しています。無地番や道路などの注記を除き、世界測地系平面直角第VIII系から経緯度に変換します。 [磐田市の配布と利用条件](https://www.city.iwata.shizuoka.jp/shiseijouhou/1006207/1002775.html)

加古川市の地番参考図は、市が公開する「令和8年度 加古川市地番参考図（土地家屋図）データ」（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)）を Queria が加工したものです。同梱の大字界から大字名を付け、地番と座標の形式をそろえています。筆界の内側にある面積ゼロの輪郭のうち、異なる頂点が3点未満のものを除き、筆の外側の輪郭と面積を保ちました。 [原典](https://opendata-api-kakogawa.jp/ckan/dataset/landhouse) [加古川市の利用規約](https://opendata-api-kakogawa.jp/ckan/dataset/landhouse/resource/9f52ea96-6e7f-4ad5-8eb2-b9c6313dcb2d)

2026年12月9日に令和8年度版を検証しました。地番・頂点のない4レコードを除き、地番付き256,158件を取り込みます。面積のない内側の輪郭を除いた形状は3件で、出力の町字・地番・形状の欠損と無効形状はいずれも0件です。

浦安市の地番参考図は、浦安市地図データの「筆－形状」（2026年4月1日時点、CC BY 4.0）を加工したものです。地番本番・枝番・孫番の桁をそろえるために付けられた先頭のゼロを取り除き、町字と地番がそろう区画の形状を経緯度に変換しています。 [原典](https://data.bodik.jp/dataset/_mapshp)

上里町の地番参考図は、町が公共データ利用規約1.0で公開する2026年1月1日時点の筆ポリゴンを加工したものです。同梱の大字コード表から大字名を付け、地番が無い区画を除き、形状を経緯度に変換しています。自己接触する輪郭のうち、境界と面積を維持できるものはリングを分け、補正した行にラベルを付けています。 [上里町の配布元](https://opendata.pref.saitama.lg.jp/resources/9184) [公共データ利用規約1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0)

津山市の地番参考図は、津山市が公共データ利用規約1.0で公開する2025年1月1日時点の地籍図を加工したものです。旧津山・加茂・阿波・勝北・久米の5地区で同梱の字コード表から町字を付け、標準地と基準地の位置と照合した結果に基づき、世界測地系第V系として経緯度に変換しました。原典に座標系の定義はありません。照合ではJGD2000とJGD2011を区別できなかったため、都道府県ごとの既存設定に合わせてJGD2011（EPSG:6673）を指定しました。輪郭と面積を保てる自己接触を補正し、形状の自己交差が残る7筆を除きます。 [津山市の配布元](https://tsuyama.dataeye.jp/datasets/6377)

2026年12月10日に5地区の原典を検証しました。地番のない5行と形状が無効な7行を除き、町字・地番・形状がそろう423,771行を取り込みます。出典URLに地区ごとのZIPを記録します。

舟形町の地番参考図は、町が[CC BY 4.0](https://www.town.funagata.yamagata.jp/s005/opendata/010/20210818131801.html)で公開する地番参考図を加工したものです。公式の名称字一覧で町字を付け、シェープファイル同梱の座標系定義に従ってJGD2000の平面直角座標第X系から経緯度に変換しています。 [舟形町の配布元](https://www.town.funagata.yamagata.jp/s012/opendata/010/010/20230711101613.html)

2026年12月10日に全44,311行を検証しました。地番のない2行と、境界と面積を保つ補正では自己交差を解消できない20行を除き、44,289行を取り込みます。

草加市の地番参考図は、草加市が公共データ利用規約1.0で公開する2026年1月1日時点の地番図です。原典の筆IDで地番情報テーブルを照合し、大字界から町字名を付けています。同じ筆に複数の地番が記載されている場合は、その対応を保持します。 [草加市の配布元](https://opendata.pref.saitama.lg.jp/datasets/3688)

2026年12月10日に原典を検証しました。地番を示す番号がない注記2,951行を除いた155,818行を取り込みます。境界と面積を保てる自己接触の輪郭は8行で補正しました。

我孫子市の地番参考図は、我孫子市がCC BY 4.0で公開する2025年1月1日時点の地番参考図を加工したものです。大字名と小字名を使い、同梱の座標系定義に従って筆界を経緯度に変換しています。 [我孫子市の案内と利用条件](https://www.city.abiko.chiba.jp/kurashi/zeikin/property/tibanzu_opendata.html)・[配布ファイル](https://opendata.pref.chiba.lg.jp/datasets/3657)

2026年12月10日に原典の94,440形状を検証しました。地番欄が空の406件、意味を確認できなかった「LS-」付きの10件、自己交差が残った37件を除き、93,987件を取り込みます。境界と面積を保てる自己接触は2件で補正しました。

橋本市の地番参考図は、市が[CC BY 2.1 JP](https://creativecommons.org/licenses/by/2.1/jp/)で公開する2026年1月1日時点の地番図を加工したものです。同梱の地番属性表と筆界を市の筆IDで結び、大字・小字コード表から町字名を付けて、JGD2000の平面直角座標第VI系から経緯度に変換しました。 [橋本市の配布元](https://www.city.hashimoto.lg.jp/shisei/hashimotoshinitsuite/toukei/opendata/23617.html)

2026年12月10日に原典を検証しました。地番属性の110,125行から、地番のない注記4,400行、所在符号付き38行、大字コード「999」を市の対照表で確認できない2行、同じ筆で地番が重複する1行を除いた105,684行を取り込みます。同じ筆に複数の異なる地番がある場合は、原典の対応を保持しています。

日光市の地番参考図は、2026年1月1日時点の筆界と地番情報を市の筆IDで結合し、土地データ定義書から大字名を付けています。1つの筆に複数の地番が付く場合はすべて載せ、地番のない区画を除きます。 [日光市の配布と利用条件](https://www.city.nikko.lg.jp/torikumi/dx/5419.html)

京都市の地番参考図は、京都市の2024年1月1日時点の固定資産税地番図（CC BY 4.0）をもとにした国土交通省の共通仕様の試作データを取り込みます。先行する `municipal_chibanzu` の京都市も、同じ試作ZIPを使用しています。 [京都市の原典](https://data.city.kyoto.lg.jp/dataset/00677/) [国土交通省の配布元](https://www.mlit.go.jp/tochi_fudousan_kensetsugyo/tochi_fudousan_kensetsugyo_tk17_000001_00063.html)

大牟田市の地番参考図は、市が CC BY 4.0 で公開する2026年1月1日時点の筆界図を加工したものです。筆界のキーを大字コードと地番に分けて同梱の大字名称に照合し、地番を数字と枝番で表せる150,410行を取り込みます。原典に座標系定義がなく、同じ地番の地価公示30地点との照合を基に世界測地系第II系を採用しました。30地点中27地点が対応する筆内、28地点が5m以内でした。出力は EPSG:6670 から経緯度に変換しています。[大牟田市の配布元](https://data.bodik.jp/dataset/402028_26) [国土数値情報 地価公示](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L01-2026.html)

中間市の地番参考図は、市が CC BY 2.1 日本で公開する2026年1月1日時点の地番図を加工したものです。分割配布されたSHP・SHX・DBFを、同じ公開バージョンであることを確認して組み合わせました。市の説明資料に記載されたJGD2000 平面直角座標系第II系で、数字と枝番の地番を持つ42,096行を経緯度に変換しました。地番を確認できない16区画を除き、輪郭と面積を保てる自己接触の11形状を補正しました。外字で記録された345筆の町名は、市の住居表示別統計表に従って「大辻町」にそろえました。[中間市の配布元](https://data.bodik.jp/dataset/402150_tibanzu) [市の説明資料](https://www.city.nakama.lg.jp/soshiki/11/19316.html)

国立市の地番参考図は、2026年1月1日時点の市の筆ポリゴンを用い、「地番不明」の区画を除いて町字と地番をそろえました。 [国立市の配布と利用条件](https://www.city.kunitachi.tokyo.jp/soshiki/Dept01/Div03/Sec01/oshirase/11883.html)

伊賀市の地番図は、市が公開する令和8年版を使用しています。大字名と小字名を町字にそろえ、地番の記載がない区画を除き、世界測地系平面直角第VI系から経緯度に変換しました。 [伊賀市の配布と利用条件](https://data.bodik.jp/dataset/_chibanzu)

西東京市の地番参考図は、2026年1月1日時点の筆ポリゴンを加工したものです。地番のない区画を除いた90,994筆を収録しました。経緯度を小数点以下10桁で出力し、輪郭と面積を保てる3筆の自己接触を補正しました。 [西東京市の配布元](https://catalog.data.metro.tokyo.lg.jp/dataset/t132292d3000000015) [東京都オープンデータ利用規約](https://portal.data.metro.tokyo.lg.jp/terms/)

## 入札・プロポーザル・補助金の巡回

`scripts/build_notices.py` は市区町村の公式サイトを巡回し、入札公告・入札結果・プロポーザル・補助金と助成のページを `municipal_notices` の `notices.notices`（1 行が 1 件）と `notices.crawls`（1 行が 1 市区町村）に書きます。巡回は Apply とは別のワークフロー（`.github/workflows/notices.yml`）で、毎月 28 日と、巡回のコードを変えたときに動きます。各市区町村のデータセットは、その時点の municipal_notices から自分の行を `notices.notice` に写します（列は `local_government_code`）。`scripts/notices.py` は同じ巡回を手元で試し、CSV に書きます。

- トップページと「くらし」「事業者」「市政」などの分類のページから、入札・契約・補助・助成などの語を含むリンクを入口にする
- 入口が見つからないときは、トップページがリンクする第 1 階層のディレクトリのページ、次に sitemap.xml で URL に nyusatsu・keiyaku・hojo などを含むものを入口にする。ディレクトリごとのサイトマップを持つサイトは、その子のサイトマップの URL をディレクトリとして使う
- 題名かパンくずにその語を含むページだけを辿る。リンクは、語を含むものか、そのページと同じディレクトリの下にあるものだけを開く
- 題名を `RULES` のキーワードで順に判定し、最初に一致した規則を `rule` 列に残す。要綱・様式・申請書などは集めない
- 集める種類へのリンクを 5 つ以上持つページは一覧（`list`）とし、そのリンクも 1 件ずつ（`link`）にする。8 文字未満のリンク（「公告文」など）は除く
- 公開日と締切日は本文の「更新日」「提出期限」「受付期間」などに続く日付から取る。暦に無い日付（13 月、2 月 30 日など）は空にし、ページの URL と記載を `notices.issues` テーブルに残す。市区町村へ知らせるための一覧
- 番号だけの公告の PDF（「告示第 207 号」など）は、PDF の 1 ページ目から件名を読んで題名にする。1 市区町村あたり 30 件まで
- robots.txt に従い、同じサイトへは 2 秒に 1 回だけ要求する。1 市区町村あたり 300 ページまで


## 町丁・地区別の人口と世帯数

台東区、函館市、日進市、小松島市が公表した住民基本台帳の人口・世帯数を、各自治体の `ods.town_population` に収録します。全国版のデータセットは `municipal_town_population` で、同じテーブル名です。

月次Applyは、各配布元がCSVで公表した基準日のうち最新の日付を選びます。更新日が同じファイルや、後から掲載し直された過去のファイルがあっても、集計の基準日で比較します。自治体ごとの基準日が異なる場合は、`reference_date` で揃えて比較できます。地区名と地区コードは原表の区分です。出典URLと利用条件は `source_url` と `source_license` に収録します。各版の履歴は同じテーブルに追記せず、最新値を更新します。
