"""Repo-wide pytest guard: the supplied challenge bundle (policy PDFs + rate grids) is not in version control
(no confirmed redistribution permission). Fail early with instructions instead of dozens of file errors."""
import pytest

from rater.registry import BUNDLE_DIR


def pytest_sessionstart(session):
    if not (BUNDLE_DIR / "MANIFEST.json").exists():
        pytest.exit(f"challenge bundle not found at {BUNDLE_DIR}: place the Vaatun starter bundle there "
                    "(or set RATER_BUNDLE_DIR). See README 'Challenge bundle'.", returncode=4)
