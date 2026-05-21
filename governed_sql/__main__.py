"""Entry point for `python -m governed_sql`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
