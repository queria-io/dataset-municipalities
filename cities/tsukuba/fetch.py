"""つくば市の HP と CKAN からファイルを取得して data/ に置く。city_models の raw が読む

1. population: 地域・年齢別人口を取得
2. ods:        自治体標準オープンデータセットの各一覧を取得

どちらも市の HP（city）と CKAN（ckan のアーカイブ）の両方から取る。

取得を毎回やり直すので、上流に新しい時点が増えれば次のビルドで自動的に入る。
モデル側にファイルを足す作業は要らない。
"""

import logging
from pathlib import Path

from pipelines import catalog, source_file
from pipelines.ods import (
    download_bicycle_parking,
    download_care_service,
    download_educational_institution,
    download_fire_hydrant,
    download_open_data_list,
    download_parking,
    download_polling_place,
    download_preschool,
    download_public_wireless_lan,
)
from pipelines.population import download_population

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("pipelines")


def main():
    # city は市の HP から、ckan（アーカイブ）は CKAN から取る
    for source, root in (("hp", "data"), ("ckan", "data/ckan")):
        logger.info("1/2: population (地域・年齢別人口, %s)", source)
        download_population(source, f"{root}/population")

        logger.info("2/2: ods (自治体標準オープンデータセットの各一覧, %s)", source)
        download_public_wireless_lan(source, f"{root}/public_wireless_lan")
        download_fire_hydrant(source, f"{root}/fire_hydrant")
        download_polling_place(source, f"{root}/polling_place", f"{root}/polling_place.csv")
        download_care_service(source, f"{root}/xlsx", f"{root}/care_service.csv")
        download_preschool(source, f"{root}/preschool")
        download_educational_institution(source, f"{root}/xlsx", f"{root}/educational_institution.csv")
        download_bicycle_parking(source, f"{root}/xlsx", f"{root}/bicycle_parking.csv")
        download_parking(source, f"{root}/xlsx", f"{root}/parking.csv")
        download_open_data_list(source, f"{root}/open_data_list")

        if source == "hp":
            logger.info("2/2: catalog (オープンデータ一覧の全ページと全ファイル)")
            catalog.crawl(f"{root}/catalog")

        # 取得したファイルの一覧。city の source_files になり、各行の source_sha256 が指す
        source_file.write(Path(root) / "source_file.parquet")


if __name__ == "__main__":
    main()
