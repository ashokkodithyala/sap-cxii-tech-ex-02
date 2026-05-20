"""Root-level entrypoint for the ETL pipeline.

Usage:
    python etl.py load data/orders.csv
"""
import sys
from pathlib import Path

# Ensure the project root is on the path so `src` is importable.
sys.path.insert(0, str(Path(__file__).parent))

from src.etl import main  # noqa: E402

if __name__ == "__main__":
    main()
