"""Summarize a single client execution without any external calls."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real2sim_client.metrics import main

if __name__ == "__main__":
    main()
