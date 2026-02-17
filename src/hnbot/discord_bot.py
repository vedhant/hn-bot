from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from hnbot.config import Settings
from hnbot.digest import generate_digest
from hnbot.hn import HNClient
from hnbot.llm import LLMConfigurationError, build_llm_facade
from hnbot.maintenance import run_maintenance
from hnbot.models import Bulletin, Digest
from hnbot.state import StatePaths
from hnbot.storage import append_jsonl, read_json, read_jsonl, write_json

logger = logging.getLogger("hnbot.discord")


@dataclass
class RuntimeConfig:
    bulletin_count: int
    provider: str
    embedding_provider: str
    style: str
    embedding_model: str


def _load_runtime_config(settings: Settings, paths: StatePaths) -> RuntimeConfig:
    raw = read_json(paths.config_json, default={})
    count = raw.get("bulletin_count")
    provider = raw.get("provider")
    embedding_provider = raw.get("embedding_provider")
    style = raw.get("style")
    embedding_model = raw.get("embedding_model")

    return RuntimeConfig(
        bulletin_count=(
            count
            if isinstance(count, int) and 1 <= count <= 20
            else settings.bulletin_count
        ),
        provider=provider if isinstance(provider, str) and provider else settings.provider,
        embedding_provider=(
            embedding_provider
            if embedding_provider in {"same", "openai", "local"}
            else settings.embedding_provider
        ),
        style=style if style in {"brief", "standard", "deep"} else settings.style,
        embedding_model=(
            embedding_model
            if isinstance(embedding_model, str) and embedding_model
            else settings.embedding_model
        ),
    )


def _save_runtime_config(paths: StatePaths, config: RuntimeConfig) -> None:
    write_json(
        paths.config_json,
        {
            "bulletin_count": config.bulletin_count,
            "provider": config.provider,
            "embedding_provider": config.embedding_provider,
            "style": config.style,
            "embedding_model": config.embedding_model,
        },
    )


class BulletinVoteView(discord.ui.View):
    def __init__(self, digest: Digest, bulletin: Bulletin, state_paths: StatePaths) -> None:
        super().__init__(timeout=None)
        self._state_paths = state_paths
        short_prefix = bulletin.section[0].upper()
        self.add_item(
            _VoteButton(
                "up",
                f"{short_prefix}+",
                digest.run_id,
                bulletin.bulletin_id,
                bulletin.section,
            )
        )
        self.add_item(
            _VoteButton(
                "down",
                f"{short_prefix}-",
                digest.run_id,
                bulletin.bulletin_id,
                bulletin.section,
            )
        )


class _VoteButton(discord.ui.Button[BulletinVoteView]):
    def __init__(
        self,
        vote: str,
        short_label: str,
        run_id: str,
        bulletin_id: str,
        section: str,
    ) -> None:
        label = f"{short_label} {'+' if vote == 'up' else '-'}"
        style = discord.ButtonStyle.success if vote == "up" else discord.ButtonStyle.danger
        custom_id = f"vote:{run_id}:{bulletin_id}:{vote}:{section}"
        super().__init__(style=style, label=label, custom_id=custom_id)
        self._vote = vote
        self._run_id = run_id
        self._bulletin_id = bulletin_id
        self._section = section

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        if self.view is None:
            await interaction.response.send_message("Vote handler unavailable.", ephemeral=True)
            return
        if interaction.user.id <= 0:
            await interaction.response.send_message("Unknown user.", ephemeral=True)
            return

        append_jsonl(
            self.view._state_paths.votes_jsonl,
            {
                "timestamp": datetime.now(tz=UTC).isoformat(),
                "run_id": self._run_id,
                "bulletin_id": self._bulletin_id,
                "section": self._section,
                "vote": self._vote,
                "user_id": interaction.user.id,
            },
        )
        logger.info(
            "Vote recorded run_id=%s bulletin_id=%s vote=%s",
            self._run_id[:8],
            self._bulletin_id,
            self._vote,
        )
        await interaction.response.send_message("Vote recorded.", ephemeral=True)


class HNBot(commands.Bot):
    def __init__(self, settings: Settings, state_paths: StatePaths) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
        self.settings = settings
        self.state_paths = state_paths
        self.runtime_config = _load_runtime_config(settings, state_paths)
        self.hn_client = HNClient(database_url=settings.hn_database_url)
        self.llm = build_llm_facade(
            self.runtime_config.provider,
            settings.model,
            self.runtime_config.embedding_provider,
            self.runtime_config.embedding_model,
        )
        self._last_digest_at: datetime | None = None
        logger.info("HNBot initialized")

    async def setup_hook(self) -> None:
        digest = self.digest_command._copy_with(
            parent=None,
            binding=self,
            set_on_binding=False,
        )
        stats = self.stats_command._copy_with(
            parent=None,
            binding=self,
            set_on_binding=False,
        )
        config = self.config_command._copy_with(
            parent=None,
            binding=self,
            set_on_binding=False,
        )

        self.tree.add_command(digest)
        self.tree.add_command(stats)
        self.tree.add_command(config)
        if self.settings.discord_guild_id is not None:
            guild = discord.Object(id=self.settings.discord_guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            logger.info(
                "Slash commands synced to guild=%s count=%d",
                self.settings.discord_guild_id,
                len(synced),
            )
        else:
            synced = await self.tree.sync()
            logger.info("Slash commands synced globally count=%d", len(synced))

    async def on_ready(self) -> None:
        if self.user is None:
            logger.info("Bot connected (user unknown)")
            return
        logger.info("Bot ready as %s (id=%s)", self.user.name, self.user.id)

    def _is_owner(self, user_id: int) -> bool:
        return user_id == self.settings.discord_owner_user_id

    async def _check_cooldown(self) -> tuple[bool, str | None]:
        if self._last_digest_at is None:
            return True, None
        cooldown = timedelta(minutes=self.settings.cooldown_minutes)
        now = datetime.now(tz=UTC)
        elapsed = now - self._last_digest_at
        if elapsed >= cooldown:
            return True, None
        wait_seconds = int((cooldown - elapsed).total_seconds())
        return False, f"Cooldown active. Try again in {wait_seconds}s."

    @app_commands.command(name="digest", description="Generate a Hacker News digest")  # type: ignore[type-var]
    async def digest_command(self, interaction: discord.Interaction[Any]) -> None:
        logger.info(
            "Received /digest command user_id=%s channel_id=%s",
            interaction.user.id,
            interaction.channel_id,
            extra={"command": "digest"},
        )
        allowed, reason = await self._check_cooldown()
        if not allowed and reason is not None:
            logger.warning("Digest blocked by cooldown: %s", reason, extra={"command": "digest"})
            await interaction.response.send_message(reason, ephemeral=True)
            return

        await interaction.response.defer(thinking=True)
        try:
            digest = await generate_digest(
                hn_client=self.hn_client,
                llm=self.llm,
                state_paths=self.state_paths,
                bulletin_count=self.runtime_config.bulletin_count,
                vote_activation_threshold=self.settings.vote_activation_threshold,
                style=self.runtime_config.style,
            )
            logger.info(
                "Posting digest run_id=%s global=%d personalized=%d",
                digest.run_id[:8],
                len(digest.global_bulletins),
                len(digest.personalized_bulletins),
                extra={"run_id": digest.run_id, "command": "digest"},
            )
            await _post_digest_messages(
                interaction,
                digest,
                max_len=1800,
                state_paths=self.state_paths,
            )

            self._last_digest_at = datetime.now(tz=UTC)
            maintenance = run_maintenance(self.state_paths, retention_days=14)
            append_jsonl(
                self.state_paths.runs_jsonl,
                {"timestamp": maintenance["timestamp"], **maintenance},
            )
            logger.info(
                "Maintenance complete removed_votes=%s removed_digests=%s removed_runs=%s",
                maintenance["removed_votes"],
                maintenance["removed_digests"],
                maintenance["removed_runs"],
                extra={"command": "digest"},
            )
        except LLMConfigurationError as exc:
            logger.error("LLM config error on /digest: %s", exc, extra={"command": "digest"})
            await interaction.followup.send(f"Configuration error: {exc}")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error on /digest", extra={"command": "digest"})
            append_jsonl(
                self.state_paths.runs_jsonl,
                {
                    "timestamp": datetime.now(tz=UTC).isoformat(),
                    "status": "error",
                    "command": "digest",
                    "error": str(exc),
                },
            )
            await interaction.followup.send("Digest failed. Error logged.")
            await _notify_owner_failure(self, str(exc))

    @app_commands.command(name="stats", description="Show digest engagement metrics")  # type: ignore[type-var]
    async def stats_command(self, interaction: discord.Interaction[Any]) -> None:
        logger.info(
            "Received /stats command user_id=%s",
            interaction.user.id,
            extra={"command": "stats"},
        )
        await interaction.response.defer(thinking=False)
        report = _build_stats_report(self.state_paths)
        await interaction.followup.send(report)

    @app_commands.command(name="config", description="Update bot config")  # type: ignore[type-var]
    @app_commands.describe(
        bulletin_count="Bulletin count per section",
        provider="Provider slug",
        style="brief, standard, or deep",
    )
    async def config_command(
        self,
        interaction: discord.Interaction[Any],
        bulletin_count: int | None = None,
        provider: str | None = None,
        style: str | None = None,
    ) -> None:
        logger.info(
            "Received /config command user_id=%s",
            interaction.user.id,
            extra={"command": "config"},
        )
        if not self._is_owner(interaction.user.id):
            logger.warning("Rejected /config from non-owner user_id=%s", interaction.user.id)
            await interaction.response.send_message("Only owner can use /config.", ephemeral=True)
            return

        if bulletin_count is None and provider is None and style is None:
            await interaction.response.send_message(
                (
                    "Current config: "
                    f"count={self.runtime_config.bulletin_count}, "
                    f"provider={self.runtime_config.provider}, "
                    f"embedding_provider={self.runtime_config.embedding_provider}, "
                    f"style={self.runtime_config.style}, "
                    f"embedding_model={self.runtime_config.embedding_model}"
                ),
                ephemeral=True,
            )
            return

        if bulletin_count is not None:
            if 1 <= bulletin_count <= 20:
                self.runtime_config.bulletin_count = bulletin_count
            else:
                await interaction.response.send_message(
                    "bulletin_count must be 1..20",
                    ephemeral=True,
                )
                return

        if provider is not None and provider.strip():
            normalized_provider = provider.strip().lower()
            if normalized_provider not in {"openai", "anthropic"}:
                await interaction.response.send_message(
                    "provider must be openai or anthropic",
                    ephemeral=True,
                )
                return
            self.runtime_config.provider = normalized_provider

        if style is not None:
            if style not in {"brief", "standard", "deep"}:
                await interaction.response.send_message(
                    "style must be brief, standard, or deep", ephemeral=True
                )
                return
            self.runtime_config.style = style

        self.llm = build_llm_facade(
            self.runtime_config.provider,
            self.settings.model,
            self.runtime_config.embedding_provider,
            self.runtime_config.embedding_model,
        )
        _save_runtime_config(self.state_paths, self.runtime_config)
        logger.info(
            "Config updated provider=%s style=%s count=%d",
            self.runtime_config.provider,
            self.runtime_config.style,
            self.runtime_config.bulletin_count,
            extra={"command": "config"},
        )
        await interaction.response.send_message(
            (
                "Config updated: "
                f"count={self.runtime_config.bulletin_count}, "
                f"provider={self.runtime_config.provider}, "
                f"style={self.runtime_config.style}"
            ),
            ephemeral=True,
        )


def _build_stats_report(paths: StatePaths) -> str:
    now = datetime.now(tz=UTC)
    cutoff = now - timedelta(days=14)

    votes = [
        record for record in read_jsonl(paths.votes_jsonl) if _record_in_window(record, cutoff)
    ]
    digests = [
        record for record in read_jsonl(paths.digests_jsonl) if _record_in_window(record, cutoff)
    ]

    delivered_global = 0
    delivered_personalized = 0
    for digest in digests:
        global_items = digest.get("global_bulletins")
        personalized_items = digest.get("personalized_bulletins")
        if isinstance(global_items, list):
            delivered_global += len(global_items)
        if isinstance(personalized_items, list):
            delivered_personalized += len(personalized_items)

    votes_global = sum(1 for record in votes if record.get("section") == "global")
    votes_personalized = sum(1 for record in votes if record.get("section") == "personalized")

    delivered_total = delivered_global + delivered_personalized
    votes_total = votes_global + votes_personalized

    overall_rate = (votes_total / delivered_total) if delivered_total > 0 else 0.0
    global_rate = (votes_global / delivered_global) if delivered_global > 0 else 0.0
    personalized_rate = (
        votes_personalized / delivered_personalized if delivered_personalized > 0 else 0.0
    )

    return "\n".join(
        [
            "HN Bot Stats (14 days)",
            f"Overall engagement: {votes_total}/{delivered_total} ({overall_rate:.1%})",
            f"Global section: {votes_global}/{delivered_global} ({global_rate:.1%})",
            (
                "Personalized section: "
                f"{votes_personalized}/{delivered_personalized} ({personalized_rate:.1%})"
            ),
        ]
    )


def _record_in_window(record: dict[str, Any], cutoff: datetime) -> bool:
    value = record.get("timestamp") or record.get("generated_at")
    if not isinstance(value, str):
        return False
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp >= cutoff


def _chunk_text(text: str, max_len: int) -> list[str]:
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines():
        projected = current_len + len(line) + 1
        if projected > max_len and current:
            chunks.append("\n".join(current).strip())
            current = [line]
            current_len = len(line) + 1
            continue
        current.append(line)
        current_len = projected

    if current:
        chunks.append("\n".join(current).strip())

    return chunks


def _render_bulletin_message(index: int, bulletin: Bulletin) -> str:
    lines = [f"{index}. **{bulletin.title}**"]
    for item in bulletin.bullets:
        lines.append(f"- {item}")
    links = [f"[HN]({bulletin.hn_link})"]
    if bulletin.source_link:
        links.append(f"[Source]({bulletin.source_link})")
    lines.append(f"Links: {' | '.join(links)}")
    return "\n".join(lines)


async def _post_bulletin_with_vote(
    interaction: discord.Interaction[Any],
    digest: Digest,
    bulletin: Bulletin,
    index: int,
    *,
    max_len: int,
    state_paths: StatePaths,
) -> None:
    text = _render_bulletin_message(index, bulletin)
    chunks = _chunk_text(text, max_len=max_len)
    for chunk in chunks[:-1]:
        await interaction.followup.send(chunk)
    await interaction.followup.send(
        chunks[-1],
        view=BulletinVoteView(digest=digest, bulletin=bulletin, state_paths=state_paths),
    )


async def _post_digest_messages(
    interaction: discord.Interaction[Any],
    digest: Digest,
    *,
    max_len: int,
    state_paths: StatePaths,
) -> None:
    header_lines = ["## HN Digest", f"Run `{digest.run_id[:8]}`"]
    if digest.learning_mode:
        header_lines.append("Personalization status: learning (fallback recommendations)")
    await interaction.followup.send("\n".join(header_lines))

    await interaction.followup.send("### Global")
    for idx, bulletin in enumerate(digest.global_bulletins, start=1):
        await _post_bulletin_with_vote(
            interaction,
            digest,
            bulletin,
            idx,
            max_len=max_len,
            state_paths=state_paths,
        )

    await interaction.followup.send("### Personalized")
    for idx, bulletin in enumerate(digest.personalized_bulletins, start=1):
        await _post_bulletin_with_vote(
            interaction,
            digest,
            bulletin,
            idx,
            max_len=max_len,
            state_paths=state_paths,
        )


async def _notify_owner_failure(bot: HNBot, error_text: str) -> None:
    owner = bot.get_user(bot.settings.discord_owner_user_id)
    if owner is None:
        try:
            owner = await bot.fetch_user(bot.settings.discord_owner_user_id)
        except Exception:  # noqa: BLE001
            return
    try:
        await owner.send(f"hnbot run failed: {error_text}")
        logger.info("Failure DM sent to owner")
    except Exception:  # noqa: BLE001
        logger.warning("Failed to send failure DM to owner")
        return


async def run_bot(settings: Settings, state_paths: StatePaths) -> None:
    bot = HNBot(settings=settings, state_paths=state_paths)
    logger.info("Connecting bot to Discord")
    await bot.start(settings.discord_bot_token)
