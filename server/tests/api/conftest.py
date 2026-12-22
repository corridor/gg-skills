from collections.abc import Callable

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.helpers import Api, shared_sessionmaker


@pytest.fixture
def make_api(db_session: AsyncSession) -> Callable[..., Api]:
    """Builds the app on the test's rolled-back session; keyword arguments replace settings or fakes."""

    def _make(**kwargs) -> Api:
        return Api(shared_sessionmaker(db_session), **kwargs)

    return _make
