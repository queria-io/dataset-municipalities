"""名古屋市の学区別・町丁目別の世帯数と人口の Excel を取得して data/ に置く。city_models の raw が読む"""

import logging

from pipelines.town_population import download_town_population

logging.basicConfig(level=logging.INFO, format="%(message)s")

download_town_population("data/town_population")
