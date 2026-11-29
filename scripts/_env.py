"""Load KEY=VALUE lines from the git-ignored repo-root .env (or RATER_ENV_FILE) into os.environ (existing vars win)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env() -> None:
    # RATER_ENV_FILE selects another file (e.g. a separate production-connected worker config); default: .env
    f = Path(os.environ["RATER_ENV_FILE"]) if os.environ.get("RATER_ENV_FILE") else ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
