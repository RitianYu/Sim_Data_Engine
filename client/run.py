"""Run the standalone client without installing the simulator."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real2sim_client.cli import entry

if __name__ == "__main__":
    entry()
