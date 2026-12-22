"""横浜市の町丁別の世帯数と人口・年齢別人口の Excel と CSV を取得して data/ に置く。city_models の raw が読む"""

import logging

from pipelines.town_population import download_town_population

logging.basicConfig(level=logging.INFO, format="%(message)s")

download_town_population("data/town_population")
