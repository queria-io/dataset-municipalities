"""公衆無線LANアクセスポイント一覧の全国のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
runpy.run_path("../../scripts/build_theme.py", run_name="__main__")
