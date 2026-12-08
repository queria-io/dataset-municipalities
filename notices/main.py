"""municipal_notices を作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "..")
runpy.run_path("../scripts/build_notices.py", run_name="__main__")
