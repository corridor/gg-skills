import asyncio
import json
import logging
import uuid
from pathlib import Path
from typing import Annotated

import anthropic
import typer
from sqlalchemy import select

from ggskills.catalog.categorize import categorize
from ggskills.catalog.discover import discover_repos
from ggskills.catalog.github import GitHub, get_token
from ggskills.catalog.importer import backfill_categories, go_live, import_repos
from ggskills.config import Settings
from ggskills.db.models import Battle, Skill, SkillVersion
from ggskills.db.session import make_engine, make_sessionmaker

app = typer.Typer(no_args_is_help=True)
catalog = typer.Typer(no_args_is_help=True, help="Skill catalog commands.")
app.add_typer(catalog, name="catalog")
sandbox = typer.Typer(no_args_is_help=True, help="Sandbox commands.")
app.add_typer(sandbox, name="sandbox")
battle = typer.Typer(no_args_is_help=True, help="Battle admin commands.")
app.add_typer(battle, name="battle")

SEED_PATH = Path(__file__).resolve().parents[3] / "data" / "seed-skills.json"


def _sessionmaker():
    return make_sessionmaker(make_engine(Settings().database_url))


@app.command("gateway")
def gateway_cmd(port: Annotated[int, typer.Option("--port")] = 8081) -> None:
    """Run the model gateway (token-checked proxy to Anthropic/OpenAI)."""
    import uvicorn

    from ggskills.gateway.app import create_gateway_app

    settings = Settings()
    sessionmaker = make_sessionmaker(make_engine(settings.database_url))
    uvicorn.run(create_gateway_app(settings, sessionmaker), host="0.0.0.0", port=port)


@app.command("api")
def api_cmd(port: Annotated[int, typer.Option("--port")] = 8080) -> None:
    """Run the web API: sign-in, battles and their live stream, voting, file previews, catalog, leaderboard."""
    import logging

    import uvicorn

    from ggskills.api.app import create_app
    from ggskills.api.auth import GitHubOAuthClient
    from ggskills.battles.files import LocalFileStore
    from ggskills.moderation import make_moderator

    logging.basicConfig(level=logging.INFO)
    log = logging.getLogger("ggskills.api")
    settings = Settings()
    moderator = make_moderator(settings)
    if not settings.github_client_id:
        log.warning("GGSKILLS_GITHUB_CLIENT_ID is not set: GitHub sign-in will not work")
    github = GitHubOAuthClient(
        settings.github_client_id,
        settings.github_client_secret,
        redirect_uri=f"{settings.public_url.rstrip('/')}/auth/github/callback",
    )
    api = create_app(
        settings,
        make_sessionmaker(make_engine(settings.database_url)),
        moderator,
        LocalFileStore(Path(settings.files_dir)),
        github,
    )
    # OAuth callback query strings contain short-lived authorization codes.
    uvicorn.run(api, host="0.0.0.0", port=port, access_log=not settings.siwc_enabled)


@battle.command("hide")
def battle_hide_cmd(battle_id: str) -> None:
    """Hide a battle: its page, stream and files 404 for everyone but its owner, and it leaves the leaderboard."""
    try:
        parsed = uuid.UUID(battle_id)
    except ValueError:
        raise typer.BadParameter(f"not a battle id: {battle_id}") from None

    async def run() -> bool:
        engine = make_engine(Settings().database_url)
        try:
            async with make_sessionmaker(engine)() as session:
                row = await session.get(Battle, parsed)
                if row is None:
                    return False
                row.hidden = True
                await session.commit()
                return True
        finally:
            await engine.dispose()

    if not asyncio.run(run()):
        raise typer.BadParameter(f"no such battle: {battle_id}")
    typer.echo(f"hidden {battle_id}")


@app.command("worker")
def worker_cmd() -> None:
    """Run the battle worker: claims queued battles and runs them, within the concurrency and spend limits."""
    import logging
    import signal

    from ggskills.battles.files import LocalFileStore
    from ggskills.battles.runner import RunnerDeps, SandboxRegistry
    from ggskills.harness.registry import harnesses
    from ggskills.sandbox.docker import DockerSandboxProvider
    from ggskills.worker import worker_loop

    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    sessionmaker = make_sessionmaker(make_engine(settings.database_url))
    deps = RunnerDeps(
        sessionmaker=sessionmaker,
        provider=DockerSandboxProvider(settings.sandbox_image, settings.sandbox_network),
        harnesses=harnesses(settings),
        files=LocalFileStore(Path(settings.files_dir)),
        settings=settings,
        registry=SandboxRegistry(sessionmaker),
    )

    async def run() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await worker_loop(deps, stop=stop)

    asyncio.run(run())


@sandbox.command("setup")
def sandbox_setup_cmd() -> None:
    """Create the isolated sandbox docker network if it does not exist."""
    from ggskills.sandbox.network import DEFAULT_NETWORK, ensure_sandbox_network

    created = ensure_sandbox_network()
    typer.echo(f"{DEFAULT_NETWORK}: {'created' if created else 'already exists'}")


def _categorizer():
    api_key = Settings().anthropic_api_key
    if not api_key:
        return None
    client = anthropic.AsyncAnthropic(api_key=api_key)

    async def tag(name: str, description: str):
        return await categorize(client, name, description)

    return tag


def _print_report(report) -> None:
    for name, value in vars(report).items():
        typer.echo(f"{name}={value}")


@catalog.command("import")
def import_cmd(
    repos: Annotated[list[str], typer.Argument(help="GitHub repos, owner/name")],
    force: Annotated[bool, typer.Option("--force", help="Rescan repos with no new pushes")] = False,
) -> None:
    """Import every skill in the given repos."""

    async def run() -> None:
        gh = GitHub(get_token())
        try:
            report = await import_repos(_sessionmaker(), gh, repos, categorize=_categorizer(), force=force)
        finally:
            await gh.aclose()
        _print_report(report)

    asyncio.run(run())


@catalog.command("import-all")
def import_all_cmd(
    with_categories: Annotated[
        bool, typer.Option("--categorize", help="Also ask Claude for a category and example tasks per new skill")
    ] = False,
) -> None:
    """One-time bulk import: search all of GitHub for skills and import every one it finds."""
    token = get_token()
    if not token:
        raise typer.BadParameter("GitHub search needs a token: set GH_TOKEN or sign in with `gh auth login`")

    async def run() -> None:
        gh = GitHub(token)
        try:
            categorizer = _categorizer() if with_categories else None
            report = await import_repos(_sessionmaker(), gh, discover_repos(gh), categorize=categorizer)
        finally:
            await gh.aclose()
        _print_report(report)

    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())


@catalog.command("categorize")
def categorize_cmd(all_skills: Annotated[bool, typer.Option("--all", help="Redo every skill")] = False) -> None:
    api_key = Settings().anthropic_api_key
    if not api_key:
        raise typer.BadParameter("GGSKILLS_ANTHROPIC_API_KEY is not set; cannot categorise skills")
    client = anthropic.AsyncAnthropic(api_key=api_key)

    async def run() -> None:
        async def tag(name: str, description: str):
            return await categorize(client, name, description)

        async with _sessionmaker()() as session:
            updated = await backfill_categories(session, tag, all_skills=all_skills)
        typer.echo(f"categorised={updated}")

    asyncio.run(run())


@catalog.command("approve")
def approve_cmd(ref: str, force: Annotated[bool, typer.Option("--force")] = False) -> None:
    repo_part, _, name = ref.rpartition("/")

    async def run() -> None:
        async with _sessionmaker()() as session:
            skill = await session.scalar(select(Skill).where(Skill.repo == repo_part, Skill.name == name))
            if skill is None:
                raise typer.BadParameter(f"no such skill: {ref}")
            if skill.flags and not force:
                raise typer.BadParameter(f"{ref} has flags {skill.flags}; use --force to approve anyway")
            version = await session.scalar(
                select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.created_at.desc())
            )
            if version is None:
                raise typer.BadParameter(f"{ref} has no version")
            await go_live(session, skill, version)
            await session.commit()
        typer.echo(f"approved {ref}")

    asyncio.run(run())


@catalog.command("list")
def list_cmd(status: Annotated[str | None, typer.Option("--status")] = None) -> None:
    async def run() -> None:
        async with _sessionmaker()() as session:
            query = select(Skill).order_by(Skill.installs.desc())
            if status:
                query = query.where(Skill.status == status)
            for s in (await session.scalars(query)).all():
                typer.echo(f"{s.status}\t{s.repo}/{s.name}\t{s.license}\t{s.installs}\t{','.join(s.flags)}")

    asyncio.run(run())


@catalog.command("export-seed")
def export_seed_cmd(out: Annotated[Path, typer.Option("--out")] = SEED_PATH) -> None:
    async def run() -> None:
        async with _sessionmaker()() as session:
            rows = (
                await session.scalars(select(Skill).where(Skill.status == "listed").order_by(Skill.repo, Skill.name))
            ).all()
            data = []
            for s in rows:
                live = await session.scalar(
                    select(SkillVersion.commit_sha).where(SkillVersion.skill_id == s.id, SkillVersion.status == "live")
                )
                data.append(
                    {
                        "repo": s.repo,
                        "name": s.name,
                        "path": s.path,
                        "license": s.license,
                        "commit": live,
                        "category": s.category,
                        "example_tasks": s.example_tasks,
                    }
                )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, indent=2) + "\n")
        typer.echo(f"wrote {len(data)} skills to {out}")

    asyncio.run(run())
