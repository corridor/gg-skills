from collections.abc import AsyncIterator, Callable

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.api.helpers import Api, Committed
from tests.gateway.helpers import shared_sessionmaker


@pytest.fixture
def make_api(db_session: AsyncSession) -> Callable[..., Api]:
    """Builds the app on the test's rolled-back session; keyword arguments replace settings or fakes."""

    def _make(**kwargs) -> Api:
        return Api(shared_sessionmaker(db_session), **kwargs)

    return _make


@pytest_asyncio.fixture
async def committed(engine: AsyncEngine, database_url: str) -> AsyncIterator[Committed]:
    tracker = Committed(async_sessionmaker(engine, expire_on_commit=False), database_url)
    try:
        yield tracker
    finally:
        await tracker.cleanup()
