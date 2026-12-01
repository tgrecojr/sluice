"""``python -m sluice``: the same entry point as the ``sluice`` command."""

import sys

from sluice.cli import main

sys.exit(main())
