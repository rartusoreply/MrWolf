import asyncio
import inspect

import pytest

from mrwolf_analyst_tools.config import AnalystToolSettings


def pytest_pyfunc_call(pyfuncitem):
    """Run async tests without requiring a third-party pytest plugin."""
    if inspect.iscoroutinefunction(pyfuncitem.obj):
        kwargs = {
            name: pyfuncitem.funcargs[name]
            for name in pyfuncitem._fixtureinfo.argnames
        }
        asyncio.run(pyfuncitem.obj(**kwargs))
        return True
    return None


@pytest.fixture
def settings() -> AnalystToolSettings:
    return AnalystToolSettings(
        MRWOLF_SEARCH_ENDPOINT="https://search.example.test",
        MRWOLF_SEARCH_API_KEY="search-secret",
        MRWOLF_SAVE_URL=(
            "https://flow.example.test/save?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun"
            "&sv=1.0&sig=save-secret"
        ),
        MRWOLF_VERIFY_URL=(
            "https://flow.example.test/verify?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun"
            "&sv=1.0&sig=verify-secret"
        ),
        MRWOLF_RETRY_BACKOFF_SECONDS=0,
    )
