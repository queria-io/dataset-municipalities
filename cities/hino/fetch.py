"""日野市オープンデータの CSV を取得して data/ に置く。city_models の raw が読む"""

import logging

from pipelines.ods import download_and_normalize

logging.basicConfig(level=logging.INFO, format="%(message)s")

download_and_normalize()
