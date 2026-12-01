"""Entry point of the packaged command line (fxlab.exe)."""

import multiprocessing
import sys

from fxlab.cli.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # research worker processes
    sys.exit(main())
