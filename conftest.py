# Ensures the repo root is on sys.path so `import governed_sql` works
# when running `pytest` from any directory.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
