"""Start an installed copy using its own code. Invoked with -I -B."""
import os
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("Reflow requires Python 3.11 or later.")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from reflow.cli import main

raise SystemExit(main())
