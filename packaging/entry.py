"""Entry point for the PyInstaller standalone binary."""
import multiprocessing
import sys

from opendive.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
