"""練馬区オープンデータサイトのファイルを取得して data/ に置く。city_models の raw が読む"""

import logging

from pipelines.bosai import download_bosai
from pipelines.geocode import geocode
from pipelines.population import download_population
from pipelines.procurement import download_procurement

logging.basicConfig(level=logging.INFO, format="%(message)s")

download_population()
download_bosai()
download_procurement("data/procurement")
geocode()
