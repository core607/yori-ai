"""Absolute entry for generated hooks (isolated from the host project's cwd)."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agent_memory.cli import main
    raise SystemExit(main())
