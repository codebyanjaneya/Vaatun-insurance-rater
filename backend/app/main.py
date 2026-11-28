"""API entry point: `uvicorn backend.app.main:app`. Loads the git-ignored .env first."""
import logging
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "scripts")]
from _env import load_env  # noqa: E402

load_env()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # request URLs carry storage object paths

import threading  # noqa: E402

from rater.registry import default_registry  # noqa: E402

from .api import create_app  # noqa: E402

app = create_app()
# parse the rate grids once in the background so the first clarification re-rating does not wait ~15 s
threading.Thread(target=default_registry, daemon=True, name="grid-warmup").start()
