import pytest
from sqlalchemy import select

from ggskills.db.models import SkillEmbedding
from ggskills.finder.embed import embed_catalog
from ggskills.finder.index import SkillIndex
from tests.api.helpers import make_skill
from tests.finder.helpers import FakeEmbedder
from tests.gateway.helpers import shared_sessionmaker

pytestmark = pytest.mark.docker


async def _catalog(db_session):
    slides, _ = await make_skill(db_session, name="slide-deck-builder")
    slides.description = "Builds presentation slides from an outline"
    tests, _ = await make_skill(db_session, name="pytest-helper")
    tests.description = "Writes unit tests for python code"
    hidden, _ = await make_skill(db_session, name="slide-secret")
    hidden.description = "Builds presentation slides"
    hidden.status = "candidate"
    await db_session.flush()
    return slides, tests, hidden


async def test_embed_catalog_embeds_listed_skills_once_and_redoes_changed_ones(db_session):
    slides, tests, _ = await _catalog(db_session)
    embedder = FakeEmbedder()
    assert await embed_catalog(db_session, embedder) == 2  # candidates wait until they're listed
    assert await embed_catalog(db_session, embedder) == 0
    tests.description = "Writes integration tests"
    await db_session.flush()
    assert await embed_catalog(db_session, embedder) == 1
    rows = (await db_session.scalars(select(SkillEmbedding))).all()
    assert {r.skill_id for r in rows} == {slides.id, tests.id}
    assert all(r.model == "fake-words" and len(r.vector) == 64 for r in rows)


async def test_index_finds_the_closest_listed_skills(db_session):
    slides, tests, _ = await _catalog(db_session)
    embedder = FakeEmbedder()
    await embed_catalog(db_session, embedder)
    index = SkillIndex(shared_sessionmaker(db_session), embedder)
    found = await index.search("make presentation slides", k=5)
    assert [c.id for c in found] == [slides.id, tests.id]
    assert found[0].score > found[1].score
    assert found[0].source_url.startswith("https://github.com/")
    assert await index.search("make presentation slides", k=1) == found[:1]


async def test_index_with_no_embeddings_finds_nothing(db_session):
    await _catalog(db_session)
    assert await SkillIndex(shared_sessionmaker(db_session), FakeEmbedder()).search("anything") == []


async def test_index_measures_how_close_given_skills_are_to_a_task(db_session):
    slides, tests, hidden = await _catalog(db_session)
    embedder = FakeEmbedder()
    await embed_catalog(db_session, embedder)
    index = SkillIndex(shared_sessionmaker(db_session), embedder)
    close = await index.closeness("make presentation slides", [slides.id, tests.id, hidden.id])
    assert set(close) == {slides.id, tests.id}  # the unlisted one isn't in the index
    assert close[slides.id] > close[tests.id]
