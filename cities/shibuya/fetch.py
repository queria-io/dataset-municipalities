"""SHIBUYA OPEN DATA（ArcGIS）の公開レイヤーを取得して data/arcgis/ に置く。city_models の raw が読む"""

import logging

from pipelines.arcgis import download

logging.basicConfig(level=logging.INFO, format="%(message)s")

download()
