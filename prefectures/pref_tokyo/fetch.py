"""東京都の都だけのテーブル（city_models の catalog・childcare・construction・hokenjo・stats・industry）の元のファイルを
data/ に取得する。main.py が build_city.py の前に実行する"""

import logging

from pipelines.childcare import download_childcare
from pipelines.construction import download_construction
from pipelines.ckan import download_catalog
from pipelines.foreign_population import download_foreign_population
from pipelines.geocode import geocode
from pipelines.hokenjo import download_hokenjo
from pipelines.labour_bonus import download_labour_bonus
from pipelines.household_budget import download_household_budget
from pipelines.household_budget_by_income import download_household_budget_by_income
from pipelines.household_budget_by_age import (
    download_household_budget_by_age,
)
from pipelines.household_budget_by_expenditure_septile import (
    download_household_budget_by_expenditure_septile,
)
from pipelines.household_budget_by_income_septile import (
    download_household_budget_by_income_septile,
)
from pipelines.household_budget_by_occupation import (
    download_household_budget_by_occupation,
)
from pipelines.household_budget_by_size import (
    download_household_budget_by_size,
)
from pipelines.household_budget_by_tenure import (
    download_household_budget_by_tenure,
)
from pipelines.household_budget_by_type import (
    download_household_budget_by_type,
)
from pipelines.household_budget_workers_by_age import (
    download_household_budget_workers_by_age,
)
from pipelines.labour_earnings import download_labour_earnings
from pipelines.labour_earnings_by_employment_type import (
    download_labour_earnings_by_employment_type,
)
from pipelines.labour_earnings_by_size import download_labour_earnings_by_size
from pipelines.labour_earnings_by_size_and_employment_type import (
    download_labour_earnings_by_size_and_employment_type,
)
from pipelines.labour_employment import download_labour_employment
from pipelines.labour_employment_by_employment_type import (
    download_labour_employment_by_employment_type,
)
from pipelines.labour_hours import download_labour_hours
from pipelines.labour_hours_by_employment_type import (
    download_labour_hours_by_employment_type,
)
from pipelines.labour_hours_by_size import download_labour_hours_by_size
from pipelines.labour_hours_by_size_and_employment_type import (
    download_labour_hours_by_size_and_employment_type,
)
from pipelines.labour_force import download_labour_force
from pipelines.labour_force_activity import download_labour_force_activity
from pipelines.labour_force_activity_quarterly import (
    download_labour_force_activity_quarterly,
)
from pipelines.labour_force_by_age import download_labour_force_by_age
from pipelines.labour_force_by_employment_type import (
    download_labour_force_by_employment_type,
)
from pipelines.labour_force_by_occupation import download_labour_force_by_occupation
from pipelines.labour_force_quarterly import download_labour_force_quarterly
from pipelines.labour_force_status_quarterly import (
    download_labour_force_status_quarterly,
)
from pipelines.labour_force_unemployment_rate import (
    download_labour_force_unemployment_rate,
)
from pipelines.labour_force_unemployment_rate_quarterly import (
    download_labour_force_unemployment_rate_quarterly,
)
from pipelines.labour_index import download_labour_index
from pipelines.labour_turnover import download_labour_turnover
from pipelines.resident_population import download_resident_population
from pipelines.seismic_risk import download_seismic_risk
from pipelines.tertiary_activity_index import download_tertiary_activity_index
from pipelines.town_population import download_town_population

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("pipelines")


def main() -> None:
    # 1. カタログメタデータ（CKAN API）
    logger.info("catalog (カタログメタデータ)")
    download_catalog("data/catalog")

    # 3. 都の保健所台帳（配布ページから CSV のリンクを解決）
    logger.info("hokenjo (保健所台帳)")
    download_hokenjo("data/hokenjo")

    # 3b. 工事情報（路上工事の住所をジオコーディングするので、その前に取る）
    logger.info("construction (工事情報)")
    download_construction("data/construction")

    # 4. 住所のジオコーディング（ods と hokenjo が書いた NDJSON の住所を読む）
    logger.info("geocode (住所のジオコーディング)")
    geocode()

    # 5. 子育て施設データ（catalog のメタデータから最新版の一覧を解決）
    logger.info("childcare (子育て施設データ)")
    download_childcare("data/childcare")

    # 6. 都の統計データ（catalog のメタデータから最新月を解決）
    logger.info("stats (住民基本台帳による世帯と人口)")
    download_resident_population("data/resident_population")

    # 6b. 都の統計データ（町丁別の世帯数と人口。年報の一覧から各年の第5表を解決する）
    logger.info("stats (町丁別の世帯数と人口)")
    download_town_population("data/town_population")

    # 7. 都の統計データ（外国人人口の時系列。1ファイルに全年が入る）
    logger.info("stats (外国人人口)")
    download_foreign_population("data/foreign_population")

    # 8. 都の統計データ（毎月勤労統計調査。年報の一覧から各年の表を解決する）
    logger.info("stats (毎月勤労統計調査)")
    download_labour_earnings("data/labour_earnings")

    # 9. 都の統計データ（毎月勤労統計調査の第6表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の労働時間)")
    download_labour_hours("data/labour_hours")

    # 10. 都の統計データ（毎月勤労統計調査の第10表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の常用労働者数)")
    download_labour_employment("data/labour_employment")

    # 11. 都の統計データ（毎月勤労統計調査の第2表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の就業形態別現金給与額)")
    download_labour_earnings_by_employment_type(
        "data/labour_earnings_by_employment_type"
    )

    # 12. 都の統計データ（毎月勤労統計調査の第7表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の就業形態別労働時間)")
    download_labour_hours_by_employment_type("data/labour_hours_by_employment_type")

    # 13. 都の統計データ（毎月勤労統計調査の第11表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の就業形態別常用労働者数)")
    download_labour_employment_by_employment_type(
        "data/labour_employment_by_employment_type"
    )

    # 14. 都の統計データ（毎月勤労統計調査の第3表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の規模別現金給与額)")
    download_labour_earnings_by_size("data/labour_earnings_by_size")

    # 15. 都の統計データ（毎月勤労統計調査の第8表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の規模別労働時間)")
    download_labour_hours_by_size("data/labour_hours_by_size")

    # 16. 都の統計データ（毎月勤労統計調査の第9表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の規模・就業形態別労働時間)")
    download_labour_hours_by_size_and_employment_type(
        "data/labour_hours_by_size_and_employment_type"
    )

    # 17. 都の統計データ（毎月勤労統計調査の第4表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の規模・就業形態別現金給与額)")
    download_labour_earnings_by_size_and_employment_type(
        "data/labour_earnings_by_size_and_employment_type"
    )

    # 18. 都の統計データ（毎月勤労統計調査の第5表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の夏季・冬季賞与)")
    download_labour_bonus("data/labour_bonus")

    # 19. 都の統計データ（毎月勤労統計調査の第12表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の産業別労働異動率)")
    download_labour_turnover("data/labour_turnover")

    # 20. 都の統計データ（毎月勤労統計調査の第13〜21表。第1表と同じ年報から取る）
    logger.info("stats (毎月勤労統計調査の規模・産業別の指数)")
    download_labour_index("data/labour_index")

    # 21. 都の統計データ（東京の労働力。年平均の一覧から各年の第1表を解決する）
    logger.info("stats (東京の労働力)")
    download_labour_force("data/labour_force")

    # 22. 都の統計データ（東京の労働力。年平均の一覧から各年の参考表を解決する）
    logger.info("stats (東京の労働力の完全失業率の比較)")
    download_labour_force_unemployment_rate("data/labour_force_unemployment_rate")

    # 23. 都の統計データ（東京の労働力。年平均の一覧から各年の第2表を解決する）
    logger.info("stats (東京の労働力の就業状態・活動状態別15歳以上人口)")
    download_labour_force_activity("data/labour_force_activity")

    # 24. 都の統計データ（東京の労働力。年平均の一覧から各年の第3表を解決する）
    logger.info("stats (東京の労働力の年齢階級別就業状態)")
    download_labour_force_by_age("data/labour_force_by_age")

    # 25. 都の統計データ（東京の労働力。年平均の一覧から各年の第6表を解決する）
    logger.info("stats (東京の労働力の主な職業別就業者数)")
    download_labour_force_by_occupation("data/labour_force_by_occupation")

    # 26. 都の統計データ（東京の労働力。年平均の一覧から各年の第8表を解決する）
    logger.info("stats (東京の労働力の年齢階級・雇用形態別の役員を除く雇用者数)")
    download_labour_force_by_employment_type("data/labour_force_by_employment_type")

    # 27. 都の統計データ（東京の労働力。四半期平均の一覧から各四半期の第1表と参考表を解決する）
    logger.info("stats (東京の労働力の四半期平均と完全失業率の比較)")
    download_labour_force_quarterly("data/labour_force_quarterly")
    download_labour_force_unemployment_rate_quarterly(
        "data/labour_force_unemployment_rate_quarterly"
    )

    # 28. 都の統計データ（東京の労働力。四半期平均の一覧から各四半期の第2表を解決する）
    logger.info("stats (東京の労働力の四半期平均の就業状態・活動状態別15歳以上人口)")
    download_labour_force_activity_quarterly("data/labour_force_activity_quarterly")

    # 29. 都の統計データ（東京の労働力。四半期平均の一覧から各四半期の第3表を解決する）
    logger.info("stats (東京の労働力の四半期平均の従業上の地位別就業者数)")
    download_labour_force_status_quarterly("data/labour_force_status_quarterly")

    # 30. 東京都生計分析調査（都民のくらしむき。年報の一覧から最新年の長期時系列表1と、各年報の第3表を解決する）
    logger.info("stats (都民のくらしむきの家計収支)")
    download_household_budget("data/household_budget")
    download_household_budget_by_income("data/household_budget_by_income")

    logger.info("stats (都民のくらしむきの階層別の表)")
    download_household_budget_by_age("data/household_budget_by_age")
    download_household_budget_by_expenditure_septile("data/household_budget_by_expenditure_septile")
    download_household_budget_by_income_septile("data/household_budget_by_income_septile")
    download_household_budget_by_occupation("data/household_budget_by_occupation")
    download_household_budget_by_size("data/household_budget_by_size")
    download_household_budget_by_tenure("data/household_budget_by_tenure")
    download_household_budget_by_type("data/household_budget_by_type")
    download_household_budget_workers_by_age("data/household_budget_workers_by_age")

    logger.info("disaster (地震の地域危険度)")
    download_seismic_risk("data/seismic_risk")

    # 31. 東京都第3次産業活動指数（CKAN のパッケージから月次の2ファイルを解決する）
    logger.info("industry (第3次産業活動指数)")
    download_tertiary_activity_index("data/tertiary_activity_index")


main()
