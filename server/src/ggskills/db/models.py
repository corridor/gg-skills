import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
    }


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    # the three GitHub columns go together: all None for someone who has only signed in another way
    github_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    login: Mapped[str | None] = mapped_column(String)
    github_created_at: Mapped[datetime | None]
    google_id: Mapped[str | None] = mapped_column(String, unique=True)
    # the verified address they sign in with, by code or with Google, in lower case; shown only to them
    sign_in_email: Mapped[str | None] = mapped_column(String, unique=True)
    # their picture at Google, shown only to them
    picture: Mapped[str | None] = mapped_column(String)
    # what they chose to be called, or their first name at Google; None shows the GitHub login
    name: Mapped[str | None] = mapped_column(String)
    # the verified admin-domain email that makes this user an admin; None for everyone else
    email: Mapped[str | None] = mapped_column(String)
    is_admin: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    chatgpt_welcome_seen: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    consented_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()


class EmailCode(Base):
    """A sign-in code sent by email. Only its digest is kept, and only for a day."""

    __tablename__ = "email_codes"
    __table_args__ = (Index("email_codes_created_at_idx", "created_at"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String)
    digest: Mapped[str] = mapped_column(String)
    tries: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = _created_at()


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (
        UniqueConstraint("repo", "name"),
        CheckConstraint(_in("status", ("candidate", "listed", "rejected")), name="skills_status_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    repo: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    path: Mapped[str] = mapped_column(String)
    license: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String)
    example_tasks: Mapped[list[str]] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    installs: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    stars: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    status: Mapped[str] = mapped_column(String, default="candidate", server_default="candidate")
    flags: Mapped[list[str]] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = _created_at()


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (
        UniqueConstraint("skill_id", "commit_sha"),
        CheckConstraint(_in("status", ("pending", "live", "retired")), name="skill_versions_status_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    commit_sha: Mapped[str] = mapped_column(String)
    # sha256 over the folder's (path, content) pairs; an unchanged folder makes no new version
    digest: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="pending", server_default="pending")
    created_at: Mapped[datetime] = _created_at()


class SkillRepo(Base):
    """A GitHub repo the catalog sync has scanned for skills; unchanged repos are not downloaded again."""

    __tablename__ = "skill_repos"

    repo: Mapped[str] = mapped_column(String, primary_key=True)
    pushed_at: Mapped[datetime | None]
    stars: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    skills: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    scanned_at: Mapped[datetime] = _created_at()


class SkillBlob(Base):
    """A skill file's bytes, stored once however many versions and skills share them."""

    __tablename__ = "skill_blobs"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class SkillFile(Base):
    __tablename__ = "skill_files"

    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skill_versions.id", ondelete="CASCADE"), primary_key=True)
    path: Mapped[str] = mapped_column(String, primary_key=True)
    blob_sha256: Mapped[str] = mapped_column(ForeignKey("skill_blobs.sha256"), index=True)
    created_at: Mapped[datetime] = _created_at()


class Chat(Base):
    """A conversation with an agent. Every new one is a repo round's AI (mode `round`, billing `local`). The other
    modes, the votes and the tables that go with them (chat_files, chat_closures, chatgpt_connections,
    moderation_attempts, gateway_tokens, skill_embeddings, finder_calls) are from the chats the site had before. They
    are kept for their rows: nothing writes to them, and only the admins' spending page reads them."""

    __tablename__ = "chats"
    __table_args__ = (
        CheckConstraint(_in("skill_side", ("a", "b")), name="chats_skill_side_check"),
        CheckConstraint(
            _in("status", ("queued", "running", "ready", "voted", "void", "auto")), name="chats_status_check"
        ),
        CheckConstraint("vote IS NULL OR " + _in("vote", ("a", "b", "tie", "bad")), name="chats_vote_check"),
        CheckConstraint(
            "result IS NULL OR " + _in("result", ("skill", "baseline", "tie", "bad")), name="chats_result_check"
        ),
        CheckConstraint(
            "result_source IS NULL OR " + _in("result_source", ("vote", "auto")), name="chats_result_source_check"
        ),
        CheckConstraint(_in("billing", ("corridor", "chatgpt", "local")), name="chats_billing_check"),
        CheckConstraint(_in("mode", ("test", "use", "round")), name="chats_mode_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # None only for a repo round's agent working without a skill
    skill_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("skill_versions.id"))
    harness: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    model_id: Mapped[str] = mapped_column(String)
    task: Mapped[str] = mapped_column(Text)
    skill_side: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="queued", server_default="queued")
    turn: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    last_activity_at: Mapped[datetime | None]
    vote: Mapped[str | None] = mapped_column(String)
    result: Mapped[str | None] = mapped_column(String)
    result_source: Mapped[str | None] = mapped_column(String)
    counted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    skill_loaded: Mapped[bool | None]
    name_leaked: Mapped[bool | None]
    failure: Mapped[dict[str, Any] | None]
    sessions: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    harness_versions: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # set once the chat's sandboxes are shut down; follow-ups are possible only while it is null
    sandboxes_closed_at: Mapped[datetime | None]
    # who pays for the model calls: Corridor's API key, the visitor's ChatGPT plan (Codex only), or the visitor's
    # own CLI subscription on their own computer (local: run by gg-login, driven from their browser)
    billing: Mapped[str] = mapped_column(String, default="corridor", server_default="corridor")
    # a local chat's current turn as handed to the visitor's browser: {"turn", "run_id", "done": {side: {...}}}
    local_run: Mapped[dict[str, Any] | None]
    # test: a blind test, the skill on one of two sides and a vote; use: one side with the skill, no vote;
    # round: the agent in a repo round, one side working on the round's files, with a skill or without
    mode: Mapped[str] = mapped_column(String, default="test", server_default="test")
    # the repo round whose files a `round` chat works on; its files are copied in before each turn and back after
    round_attempt_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("round_attempts.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = _created_at()


class ChatEvent(Base):
    __tablename__ = "chat_events"
    __table_args__ = (Index("ix_chat_events_chat_id_id", "chat_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String)
    turn: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    hidden_before_vote: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()


class ChatFile(Base):
    __tablename__ = "chat_files"

    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True)
    side: Mapped[str] = mapped_column(String, primary_key=True)
    path: Mapped[str] = mapped_column(String, primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = _created_at()


class ChatFollowup(Base):
    """A follow-up message sent to both sides of a chat; the worker claims queued ones like chats."""

    __tablename__ = "chat_followups"
    __table_args__ = (
        CheckConstraint(_in("status", ("queued", "running", "done")), name="chat_followups_status_check"),
        Index("ix_chat_followups_status_created_at", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    turn: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="queued", server_default="queued")
    created_at: Mapped[datetime] = _created_at()


class ChatClosure(Base):
    """Asks the worker that holds a chat's sandboxes to shut them down (written when the visitor votes)."""

    __tablename__ = "chat_closures"

    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = _created_at()


class ChatGPTConnection(Base):
    """A visitor's Sign in with ChatGPT tokens, encrypted at rest; never sent into a sandbox."""

    __tablename__ = "chatgpt_connections"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    client_id: Mapped[str] = mapped_column(String)
    account_id: Mapped[str] = mapped_column(String)  # the ID token's `sub`
    access_token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    refresh_token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    id_token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[list[str]] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    expires_at: Mapped[datetime]
    earliest_refresh_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ModerationAttempt(Base):
    """One task sent to moderation; capped per user per day so rejected tasks can't run up model spend."""

    __tablename__ = "moderation_attempts"
    __table_args__ = (Index("ix_moderation_attempts_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    allowed: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()


class GatewayToken(Base):
    __tablename__ = "gateway_tokens"
    __table_args__ = (CheckConstraint(_in("side", ("a", "b")), name="gateway_tokens_side_check"),)

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String)
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    upstream_errors: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # the visitor's ChatGPT plan hit its usage limit on this token (ChatGPT-billed chats)
    plan_limited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # the visitor ran out of their daily budget on this token (Corridor-billed chats)
    budget_limited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    skill_loaded: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    token_cap: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _created_at()


class SkillEmbedding(Base):
    """A skill's meaning as a vector, for the skill finder's search. Recomputed when the text or the model changes."""

    __tablename__ = "skill_embeddings"

    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String)
    # SHA-256 of the embedded text, so a changed description is re-embedded
    text_hash: Mapped[str] = mapped_column(String)
    vector: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    created_at: Mapped[datetime] = _created_at()


class FinderCall(Base):
    """One skill-finder request: who asked, and the model tokens it cost Corridor."""

    __tablename__ = "finder_calls"
    __table_args__ = (Index("ix_finder_calls_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # the model the agent used, or "" when it fell back to plain search
    model: Mapped[str] = mapped_column(String)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = _created_at()


class GamePuzzle(Base):
    """One round of a day, whose rounds share its number. Each has a question and the AI's answer to it, written with a
    skill and without. Imposter hides one of the two among four answers by people; "Pick your partner" shows both.
    A row is never edited or deleted: it is the record of what players were shown."""

    __tablename__ = "game_puzzles"
    __table_args__ = (
        UniqueConstraint("number", "round"),
        Index("game_puzzles_day_round_key", "day", "round", unique=True, postgresql_where=text("retired_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    number: Mapped[int] = mapped_column(Integer)
    # from 1
    round: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String)
    # which game it is: "imposter" or "better"
    kind: Mapped[str] = mapped_column(String, default="imposter", server_default="imposter")
    question: Mapped[str] = mapped_column(Text)
    # when and where people answered it, in Imposter
    year: Mapped[int | None] = mapped_column(Integer)
    source_name: Mapped[str | None] = mapped_column(String)
    source_url: Mapped[str | None] = mapped_column(String)
    # in Imposter, four of {"text", "author", "year", "url", "license", "license_url"}
    humans: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    skill_name: Mapped[str] = mapped_column(String)
    skill_url: Mapped[str] = mapped_column(String)
    # finishes the sentence "The AI used <skill>, which ..."
    skill_does: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    # what the AI was asked; the answer with the skill was also told to use it
    prompt: Mapped[str | None] = mapped_column(Text)
    ai_with_skill: Mapped[str] = mapped_column(Text)
    ai_without_skill: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    # when its day was taken off the schedule to make room for another
    retired_at: Mapped[datetime | None]


class GamePlayer(Base):
    """Someone who plays the daily game: a browser at first, joined to a user's player once they sign in."""

    __tablename__ = "game_players"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    # the user's player this browser's plays went to. Left with it are rounds the user had already played
    joined_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("game_players.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = _created_at()


class GamePlay(Base):
    """One player's go at one puzzle. In Imposter answers are numbered 0 to 3 for the people and 4 for the AI. In "Which
    is better?" 0 is the one without the skill and 1 the one with it."""

    __tablename__ = "game_plays"
    __table_args__ = (Index("ix_game_plays_player_id", "player_id"),)

    puzzle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("game_puzzles.id"), primary_key=True)
    player_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("game_players.id", ondelete="CASCADE"), primary_key=True)
    # in Imposter, whether this player's AI answer is the one written with the skill
    with_skill: Mapped[bool] = mapped_column(Boolean)
    # the answers in the order this player sees them
    shown: Mapped[list[int]] = mapped_column(JSONB)
    # in "Pick your partner", only the answer they preferred
    guesses: Mapped[list[int]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    started_at: Mapped[datetime]
    # set while the player has put the round aside; resuming moves started_at on by the time away
    paused_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # whether they found the AI; null until finished, and in "Pick your partner"
    found: Mapped[bool | None]


class GameEvent(Base):
    """One step of a play and when it happened. Rows are only ever added."""

    __tablename__ = "game_events"
    __table_args__ = (
        # a play that moves to a user takes its events along
        ForeignKeyConstraint(
            ["puzzle_id", "player_id"],
            ["game_plays.puzzle_id", "game_plays.player_id"],
            onupdate="CASCADE",
            ondelete="CASCADE",
        ),
        Index("ix_game_events_play", "puzzle_id", "player_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    puzzle_id: Mapped[uuid.UUID]
    player_id: Mapped[uuid.UUID]
    # "start", "pause", "resume" or "guess"
    event: Mapped[str] = mapped_column(String)
    # the answer guessed or voted for, numbered as in GamePlay
    answer: Mapped[int | None] = mapped_column(Integer)
    at: Mapped[datetime]


class RoundProblem(Base):
    """A repo round: a small codebase and the parts to work through in it, each graded by hidden tests. Loaded with
    `ggskills rounds add`, never from the public repo. A row is never edited: a new version of a problem is a new row,
    and the old one is retired, so every run keeps the exact tests that judged it."""

    __tablename__ = "round_problems"
    __table_args__ = (
        Index("round_problems_slug_key", "slug", unique=True, postgresql_where=text("retired_at IS NULL")),
        CheckConstraint(_in("difficulty", ("easy", "medium", "hard")), name="round_problems_difficulty_check"),
        CheckConstraint(_in("language", ("python", "typescript")), name="round_problems_language_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(String)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String)
    difficulty: Mapped[str] = mapped_column(String)
    language: Mapped[str] = mapped_column(String)
    tags: Mapped[list[str]] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    # one sentence for the list
    summary: Mapped[str] = mapped_column(Text)
    # Markdown: what the codebase is
    statement: Mapped[str] = mapped_column(Text)
    # the interview it is practice for, {"company", "round", "minutes", "reports", "url"}: `reports` is how many
    # candidates say they were asked this very question, and `url` where; both missing when it only follows the format
    interview: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # the open-source project the code is from, {"name", "url", "about", "license", "stars", "fix"}: `fix` is where the
    # project fixed it, sent only once the round is solved. None for code written for the round
    source: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # the parts in order, each {"title", "body", "skills", "question", "answer"}: the text in Markdown, the skills that
    # suit it by name, and what an interviewer asks once it passes
    stages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # each part's hidden tests, {path: text}, in the same order as `stages`; never sent to a browser or an agent
    stage_tests: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # the starting repository, {path: text}
    files: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()
    retired_at: Mapped[datetime | None]


class RoundAttempt(Base):
    """One visitor's working copy of a round: the files as they last saved them, and how far they've got."""

    __tablename__ = "round_attempts"
    __table_args__ = (UniqueConstraint("user_id", "slug"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String)
    files: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # the parts open to them: a submission that passes all of them opens the next
    unlocked: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    # when the clock started; starting over restarts it
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # when a submission first passed the last part
    solved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()


class RoundRun(Base):
    """A run of a round's tests: `run` is the visible tests, `submit` adds the hidden tests of the open parts. The
    worker grades queued ones in a fresh sandbox. Rows are kept for good, with the files they graded."""

    __tablename__ = "round_runs"
    __table_args__ = (
        CheckConstraint(_in("kind", ("run", "submit")), name="round_runs_kind_check"),
        CheckConstraint(_in("status", ("queued", "running", "done", "error")), name="round_runs_status_check"),
        Index("ix_round_runs_status_created_at", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("round_attempts.id", ondelete="CASCADE"), index=True)
    problem_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("round_problems.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="queued", server_default="queued")
    files: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # how many parts' hidden tests it ran (0 for `run`)
    stages_graded: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # {"tests": [...], "stages": [...], "passed", "duration_ms", "error"}
    results: Mapped[dict[str, Any] | None]
    output: Mapped[str | None] = mapped_column(Text)
    # a submission that passed every test it ran
    passed: Mapped[bool | None]
    # the agents and skills that had worked on the attempt by then: {"agents": [{"harness", "model", "skill"}]}
    assist: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created_at()
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
