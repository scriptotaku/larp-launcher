"""Local play-session history and statistics aggregation.

Lifetime playtime remains part of each game definition. This module stores
completed sessions separately so charts never pretend that imported lifetime
hours have a known date or time.
"""

from calendar import day_name
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import json
import fcntl
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional
from uuid import uuid4


SCHEMA_VERSION = 1


def _json_safe(value: Any):
    """Return a JSON-compatible copy of a value.

    Statistics are passed between the GTK view, optional integrations, and
    export files.  Keeping this conversion in one place prevents tuples,
    ``defaultdict`` instances, or future dataclass fields from leaking into
    callers that expect a plain JSON payload.
    """

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())
    if hasattr(value, "__dict__"):
        return _json_safe(vars(value))
    return str(value)


def _local_datetime(value: str, timezone) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone)
    return parsed.astimezone(timezone)


@dataclass(frozen=True)
class SessionRecord:
    game_id: str
    title: str
    started_at: str
    ended_at: str
    duration_seconds: int
    runner: str = ""
    source: str = "direct"
    session_id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        if not self.game_id.strip():
            raise ValueError("game_id must not be empty")
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        datetime.fromisoformat(self.started_at)
        datetime.fromisoformat(self.ended_at)

    def to_dict(self):
        data = asdict(self)
        data["schema_version"] = SCHEMA_VERSION
        return data

    @classmethod
    def from_dict(cls, data):
        if int(data.get("schema_version", SCHEMA_VERSION)) != SCHEMA_VERSION:
            raise ValueError("unsupported session-history schema")
        return cls(
            game_id=str(data["game_id"]),
            title=str(data.get("title") or data["game_id"]),
            started_at=str(data["started_at"]),
            ended_at=str(data["ended_at"]),
            duration_seconds=int(data["duration_seconds"]),
            runner=str(data.get("runner", "")),
            source=str(data.get("source", "direct")),
            session_id=str(data.get("session_id") or uuid4()),
        )


class SessionHistory:
    """Append-only JSONL storage for completed sessions.

    A malformed or partially written line is ignored when loading, so one
    interrupted write cannot hide the rest of the history.
    """

    def __init__(self, path):
        self.path = Path(path)

    def append(self, session: SessionRecord):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            session.to_dict(), ensure_ascii=False, separators=(",", ":")
        )
        with self.path.with_name(self.path.name + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.path.open("a+b") as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell():
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":
                        handle.write(b"\n")
                handle.write((payload + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())

    def load(self):
        if not self.path.exists():
            return []

        sessions = []
        with self.path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    sessions.append(SessionRecord.from_dict(json.loads(line)))
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    continue
        return sessions

    def export(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        payload = {
            "schema_version": SCHEMA_VERSION,
            "sessions": [session.to_dict() for session in self.load()],
        }
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(destination)

    def clear(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_name(self.path.name + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass


@dataclass(frozen=True)
class StatisticsSnapshot:
    recorded_total_seconds: int
    last_7_days_seconds: int
    last_30_days_seconds: int
    previous_30_days_seconds: int
    session_count: int
    average_session_seconds: int
    longest_session_seconds: int
    active_days: int
    current_streak_days: int
    longest_streak_days: int
    library_game_count: int
    played_game_count: int
    never_played_count: int
    lifetime_total_seconds: int
    most_played_recorded_game: Optional[dict]
    most_played_lifetime_game: Optional[dict]
    daily_seconds: dict
    weekday_seconds: tuple
    hourly_seconds: tuple
    by_game: dict
    by_runner: dict
    by_source: dict
    # Derived highlights are optional/defaulted so callers that construct a
    # snapshot directly remain compatible with the original API.
    most_played_date: Optional[dict] = None
    most_played_weekday: Optional[dict] = None
    most_played_hour: Optional[dict] = None
    recent_trend: dict = field(default_factory=dict)
    first_played_at: Optional[str] = None
    last_played_at: Optional[str] = None

    def to_dict(self):
        """Return a JSON-safe, plain-dictionary representation."""

        return _json_safe(asdict(self))

    def summary(self):
        """Return the compact payload used by dashboard/overview views.

        ``to_dict`` is useful for complete exports; this deliberately keeps
        the common dashboard values grouped and avoids copying the full
        per-game/session breakdown into a small UI refresh payload.
        """

        return _json_safe({
            "totals": {
                "recorded_seconds": self.recorded_total_seconds,
                "lifetime_seconds": self.lifetime_total_seconds,
                "last_7_days_seconds": self.last_7_days_seconds,
                "last_30_days_seconds": self.last_30_days_seconds,
            },
            "activity": {
                "sessions": self.session_count,
                "active_days": self.active_days,
                "played_games": self.played_game_count,
                "never_played_games": self.never_played_count,
                "average_session_seconds": self.average_session_seconds,
                "longest_session_seconds": self.longest_session_seconds,
                "current_streak_days": self.current_streak_days,
                "longest_streak_days": self.longest_streak_days,
            },
            "highlights": {
                "most_played_recorded_game": self.most_played_recorded_game,
                "most_played_lifetime_game": self.most_played_lifetime_game,
                "most_played_date": self.most_played_date,
                "most_played_weekday": self.most_played_weekday,
                "most_played_hour": self.most_played_hour,
                "first_played_at": self.first_played_at,
                "last_played_at": self.last_played_at,
            },
            "trend": self.recent_trend,
        })


def build_game_activity(sessions: Iterable[SessionRecord], game_id: str, *, limit=50):
    """Return a serializable activity detail for one game.

    The result is intentionally derived only from local session records.  It
    gives callers a stable payload for a detail page without exposing the
    append-only storage object or mutating history.
    """

    matching = [session for session in sessions if session.game_id == game_id]
    matching.sort(key=lambda session: session.started_at, reverse=True)
    if not matching:
        return {
            "game_id": str(game_id),
            "title": "",
            "session_count": 0,
            "total_seconds": 0,
            "longest_session_seconds": 0,
            "first_started_at": None,
            "last_ended_at": None,
            "sessions": [],
        }
    chronological = sorted(matching, key=lambda session: session.started_at)
    return {
        "game_id": str(game_id),
        "title": matching[0].title,
        "session_count": len(matching),
        "total_seconds": sum(session.duration_seconds for session in matching),
        "longest_session_seconds": max(session.duration_seconds for session in matching),
        "first_started_at": chronological[0].started_at,
        "last_ended_at": max(session.ended_at for session in matching),
        "sessions": [session.to_dict() for session in matching[:max(0, int(limit))]],
    }


def _streaks(active_dates, today):
    if not active_dates:
        return 0, 0

    ordered = sorted(set(active_dates))
    longest = 1
    running = 1
    for previous, current in zip(ordered, ordered[1:]):
        if current == previous + timedelta(days=1):
            running += 1
            longest = max(longest, running)
        else:
            running = 1

    latest = ordered[-1]
    if latest not in (today, today - timedelta(days=1)):
        return 0, longest

    current = 1
    for index in range(len(ordered) - 1, 0, -1):
        if ordered[index] == ordered[index - 1] + timedelta(days=1):
            current += 1
        else:
            break
    return current, longest


def _safe_playtime(game):
    try:
        return max(0, int(game.get("playtime", 0)))
    except (TypeError, ValueError):
        return 0


def _hour_label(hour):
    """Format a 24-hour clock value without relying on platform strftime."""

    hour = int(hour) % 24
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def _write_json_atomic(destination, payload):
    """Write a JSON payload atomically and return the destination path."""

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(_json_safe(payload), handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(destination)
    return destination


def statistics_summary(
    sessions: Iterable[SessionRecord],
    games: Iterable[Mapping] = (),
    now: Optional[datetime] = None,
):
    """Build and return the compact, JSON-safe dashboard summary."""

    return build_statistics(sessions, games, now).summary()


def export_statistics(
    sessions: Iterable[SessionRecord],
    destination,
    games: Iterable[Mapping] = (),
    now: Optional[datetime] = None,
):
    """Atomically export a complete statistics snapshot as JSON.

    The payload includes both the complete snapshot and a compact summary so
    future versions can add charts without breaking lightweight consumers.
    """

    snapshot = build_statistics(sessions, games, now)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "snapshot": snapshot.to_dict(),
        "summary": snapshot.summary(),
    }
    return _write_json_atomic(destination, payload)


def build_statistics(
    sessions: Iterable[SessionRecord],
    games: Iterable[Mapping] = (),
    now: Optional[datetime] = None,
):
    """Build all values needed by the statistics panel.

    Session charts use only timestamped session records. Library lifetime
    totals use each game's cumulative playtime, including imported totals.
    """

    now = now or datetime.now().astimezone()
    if now.tzinfo is None:
        now = now.astimezone()
    timezone = now.tzinfo
    sessions = list(sessions)
    games = list(games)

    daily = {
        (now.date() - timedelta(days=offset)).isoformat(): 0
        for offset in range(29, -1, -1)
    }
    weekdays = [0] * 7
    hours = [0] * 24
    by_game = defaultdict(lambda: {
        "title": "",
        "seconds": 0,
        "sessions": 0,
        "longest_session_seconds": 0,
        "first_started_at": None,
        "last_ended_at": None,
    })
    by_runner = defaultdict(int)
    by_source = defaultdict(int)
    date_totals = defaultdict(int)
    active_dates = set()
    recorded_total = 0
    last_7 = 0
    last_30 = 0
    previous_30 = 0
    longest_session = 0
    earliest_started = None
    first_started_at = None
    latest_ended = None
    last_ended_at = None

    cutoff_7 = now - timedelta(days=7)
    cutoff_30 = now - timedelta(days=30)
    cutoff_60 = now - timedelta(days=60)
    for session in sessions:
        started = _local_datetime(session.started_at, timezone)
        ended = _local_datetime(session.ended_at, timezone)
        duration = session.duration_seconds
        recorded_total += duration
        longest_session = max(longest_session, duration)
        active_dates.add(started.date())
        date_totals[started.date().isoformat()] += duration
        weekdays[started.weekday()] += duration
        hours[started.hour] += duration

        if earliest_started is None or started < earliest_started:
            earliest_started = started
            first_started_at = session.started_at
        if latest_ended is None or ended > latest_ended:
            latest_ended = ended
            last_ended_at = session.ended_at

        date_key = started.date().isoformat()
        if date_key in daily:
            daily[date_key] += duration
        if ended >= cutoff_7:
            last_7 += duration
        if ended >= cutoff_30:
            last_30 += duration
        elif ended >= cutoff_60:
            previous_30 += duration

        game_stats = by_game[session.game_id]
        game_stats["title"] = session.title
        game_stats["seconds"] += duration
        game_stats["sessions"] += 1
        game_stats["longest_session_seconds"] = max(
            game_stats["longest_session_seconds"], duration
        )
        first_started = game_stats["first_started_at"]
        if first_started is None or started < _local_datetime(first_started, timezone):
            game_stats["first_started_at"] = session.started_at
        last_ended = game_stats["last_ended_at"]
        if last_ended is None or ended > _local_datetime(last_ended, timezone):
            game_stats["last_ended_at"] = session.ended_at
        by_runner[session.runner or "Unknown"] += duration
        by_source[session.source or "direct"] += duration

    current_streak, longest_streak = _streaks(active_dates, now.date())
    most_played_date = None
    if date_totals:
        date_key, date_seconds = max(date_totals.items(), key=lambda item: item[1])
        most_played_date = {"date": date_key, "seconds": date_seconds}
    most_played_weekday = None
    most_played_hour = None
    if recorded_total:
        weekday_index = max(range(7), key=weekdays.__getitem__)
        hour_index = max(range(24), key=hours.__getitem__)
        most_played_weekday = {
            "index": weekday_index,
            "name": day_name[weekday_index],
            "seconds": weekdays[weekday_index],
        }
        most_played_hour = {
            "hour": hour_index,
            "label": _hour_label(hour_index),
            "seconds": hours[hour_index],
        }

    change_seconds = last_30 - previous_30
    if previous_30:
        change_percent = round(change_seconds / previous_30 * 100, 1)
    elif last_30:
        # There is no meaningful denominator, but a new period with activity
        # is still useful to present as growth in a dashboard.
        change_percent = 100.0
    else:
        change_percent = 0.0
    recent_trend = {
        "period_days": 30,
        "current_seconds": last_30,
        "previous_seconds": previous_30,
        "change_seconds": change_seconds,
        "change_percent": change_percent,
        "direction": (
            "up" if change_seconds > 0 else
            "down" if change_seconds < 0 else "steady"
        ),
    }
    recorded_leader = None
    if by_game:
        game_id, values = max(by_game.items(), key=lambda item: item[1]["seconds"])
        recorded_leader = {"game_id": game_id, **values}

    lifetime_total = 0
    played_games = 0
    lifetime_leader = None
    for game in games:
        playtime = _safe_playtime(game)
        lifetime_total += playtime
        if playtime > 0:
            played_games += 1
        if lifetime_leader is None or playtime > lifetime_leader["seconds"]:
            lifetime_leader = {
                "game_id": str(game.get("gameid", "")),
                "title": str(game.get("title") or game.get("gameid") or "Unknown"),
                "seconds": playtime,
            }

    if lifetime_leader and lifetime_leader["seconds"] <= 0:
        lifetime_leader = None

    session_count = len(sessions)
    return StatisticsSnapshot(
        recorded_total_seconds=recorded_total,
        last_7_days_seconds=last_7,
        last_30_days_seconds=last_30,
        previous_30_days_seconds=previous_30,
        session_count=session_count,
        average_session_seconds=(recorded_total // session_count if session_count else 0),
        longest_session_seconds=longest_session,
        active_days=len(active_dates),
        current_streak_days=current_streak,
        longest_streak_days=longest_streak,
        library_game_count=len(games),
        played_game_count=played_games,
        never_played_count=len(games) - played_games,
        lifetime_total_seconds=lifetime_total,
        most_played_recorded_game=recorded_leader,
        most_played_lifetime_game=lifetime_leader,
        daily_seconds=daily,
        weekday_seconds=tuple(weekdays),
        hourly_seconds=tuple(hours),
        by_game=dict(by_game),
        by_runner=dict(by_runner),
        by_source=dict(by_source),
        most_played_date=most_played_date,
        most_played_weekday=most_played_weekday,
        most_played_hour=most_played_hour,
        recent_trend=recent_trend,
        first_played_at=first_started_at,
        last_played_at=last_ended_at,
    )
