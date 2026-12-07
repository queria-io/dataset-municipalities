"""いちき串木野市のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
runpy.run_path("../../scripts/build_city.py", run_name="__main__")
