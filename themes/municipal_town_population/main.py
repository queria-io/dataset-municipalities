"""町丁・地区別の人口と世帯数の全国のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
runpy.run_path("../../scripts/build_theme.py", run_name="__main__")
