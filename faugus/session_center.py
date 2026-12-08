"""Pure helpers for inspecting launcher sessions that are currently running."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class ActiveSession:
    """A normalized view of one entry in ``running.json``."""

    game_id: str
    title: str
    runner: str
    pid: int | None
    started_at: str | None
    elapsed_seconds: int
    source: str = ""


def _pid(value: Any) -> int | None:
    if isinstance(value, Mapping):
        for key in ("pid", "process", "value"):
            if key in value:
                return _pid(value[key])
        for nested in value.values():
            result = _pid(nested)
            if result is not None:
                return result
        return None
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _start_value(value: Any) -> Any:
    if isinstance(value, (tuple, list)):
        return value[0] if value else None
    if isinstance(value, Mapping):
        for key in ("started_at", "start_time", "started", "start"):
            if key in value:
                return value[key]
    return value


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        try:
            parsed = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        # Launcher start timestamps use local wall time when no offset is stored.
        parsed = parsed.astimezone()
    return parsed


def _game_index(games: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {
        str(game.get("gameid")): game
        for game in games
        if isinstance(game, Mapping) and game.get("gameid")
    }


def build_active_sessions(
    running: Mapping[str, Any] | None,
    games: Iterable[Mapping[str, Any]] = (),
    play_sessions: Mapping[str, Any] | None = None,
    pid_starts: Mapping[str, Any] | None = None,
    *,
    now: datetime | None = None,
) -> list[ActiveSession]:
    """Normalize running state and launcher metadata for a session dashboard.

    ``running.json`` intentionally stores only PIDs.  Start times come from the
    launcher's in-memory ``play_sessions`` map when available; entries without a
    start time remain visible with zero elapsed time rather than being guessed.
    """
    if not isinstance(running, Mapping):
        return []
    game_index = _game_index(games)
    session_index = play_sessions if isinstance(play_sessions, Mapping) else {}
    process_index = pid_starts if isinstance(pid_starts, Mapping) else {}
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.astimezone()

    result: list[ActiveSession] = []
    for raw_game_id, raw_pid in running.items():
        game_id = str(raw_game_id)
        game = game_index.get(game_id, {})
        start = _parse_datetime(_start_value(session_index.get(game_id)))
        if start is None:
            start = _parse_datetime(_start_value(process_index.get(game_id)))
        elapsed = 0
        if start is not None:
            elapsed = max(0, int((reference - start).total_seconds()))
        runner = str(game.get("runner") or "Unknown")
        if isinstance(raw_pid, Mapping) and raw_pid.get("runner"):
            runner = str(raw_pid["runner"])
        result.append(ActiveSession(
            game_id=game_id,
            title=str(game.get("title") or game.get("name") or game_id),
            runner=runner,
            pid=_pid(raw_pid),
            started_at=start.isoformat() if start else None,
            elapsed_seconds=elapsed,
            source=str(game.get("source") or ""),
        ))
    return sorted(result, key=lambda item: (item.elapsed_seconds, item.title.lower()), reverse=True)


def format_elapsed(seconds: int | float | None) -> str:
    """Format a live duration compactly for a row in the Session Center."""
    total = max(0, int(seconds or 0))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"
