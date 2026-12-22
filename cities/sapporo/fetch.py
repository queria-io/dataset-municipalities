"""札幌市の町名・条丁目別の世帯数と人口（総数、年齢階級別）の CSV を取得して data/ に置く。city_models の raw が読む"""

import logging

from pipelines.town_population import download_town_population
from pipelines.town_population_by_age import download_town_population_by_age

logging.basicConfig(level=logging.INFO, format="%(message)s")

download_town_population("data/town_population")
download_town_population_by_age("data/town_population_by_age")
