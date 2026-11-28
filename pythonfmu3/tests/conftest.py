import importlib.util
import os

import pytest

# The FMU round-trip tests (test_integration, test_logger, test_multiple_fmus) skip when
# fmpy is missing. Set PYTHONFMU3_REQUIRE_FMPY=1 (CI does) to make that an error instead,
# so a run without fmpy can't pass while silently leaving them out.
REQUIRE_FMPY = os.environ.get("PYTHONFMU3_REQUIRE_FMPY", "").lower() in ("1", "true", "yes")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "requirements(pkg): mark test as requiring the specified package"
    )
    if REQUIRE_FMPY and importlib.util.find_spec("fmpy") is None:
        raise pytest.UsageError(
            "PYTHONFMU3_REQUIRE_FMPY is set but fmpy is not installed: pip install fmpy")
