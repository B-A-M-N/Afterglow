"""`python -m C` opens the Afterglow host console by default."""
import sys

from .companion import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["window"]))
