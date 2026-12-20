"""Run isolated API contract and access-control tests."""

import pytest

if __name__ == "__main__":
    raise SystemExit(
        pytest.main(["tests/test_core.py", "tests/test_production.py", "-q"])
    )
