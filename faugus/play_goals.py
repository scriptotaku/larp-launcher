"""Helpers for small, local playtime goals shown in the statistics panel."""

from __future__ import annotations


DEFAULT_WEEKLY_GOAL_SECONDS = 5 * 60 * 60


def goal_progress(seconds, goal_seconds=DEFAULT_WEEKLY_GOAL_SECONDS) -> float:
    """Return progress as a value between 0 and 1."""

    try:
        current = max(0, int(seconds))
        goal = int(goal_seconds)
    except (TypeError, ValueError):
        return 0.0
    if goal <= 0:
        return 1.0 if current else 0.0
    return min(1.0, current / goal)


def goal_summary(seconds, goal_seconds=DEFAULT_WEEKLY_GOAL_SECONDS) -> dict:
    """Return stable display data for a weekly goal card."""

    try:
        current = max(0, int(seconds))
    except (TypeError, ValueError):
        current = 0
    try:
        goal = max(0, int(goal_seconds))
    except (TypeError, ValueError):
        goal = DEFAULT_WEEKLY_GOAL_SECONDS
    completed = goal == 0 or current >= goal
    return {
        "seconds": current,
        "goal_seconds": goal,
        "progress": goal_progress(current, goal),
        "completed": completed,
        "remaining_seconds": max(0, goal - current),
    }
