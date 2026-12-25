"""Short HD packaged GUI trial with browser and forced publisher failure."""
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    tool = Path(__file__).with_name("endurance_check.py")
    sys.exit(subprocess.call(["xvfb-run", "-a", "-s", "-screen 0 1440x900x24 -nolisten tcp",
        sys.executable, "-Bu", str(tool), *sys.argv[1:], "--minutes", "0", "--hd", "--browser", "--fault"]))
