"""Find likely replacement files when a game's executable moved.

The relinker is deliberately read-only.  It only searches user-selected import
roots and returns ranked candidates; callers decide whether to update a game.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import re


@dataclass(frozen=True)
class RelinkCandidate:
    """A possible replacement executable and the reason it matched."""

    path: str
    score: int
    reason: str


_ALLOWED_SUFFIXES = {".appimage", ".bat", ".cmd", ".exe", ".sh", ".x86", ".x86_64"}
_IGNORED_TOKENS = {
    "crash",
    "dxsetup",
    "installer",
    "install",
    "redist",
    "redistributable",
    "setup",
    "unins",
    "uninstall",
    "update",
    "updater",
    "vcredist",
}


def _get(game, key, default=""):
    if isinstance(game, dict):
        return game.get(key, default)
    return getattr(game, key, default)


def _tokens(value):
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if len(token) > 1
    }


def _is_ignored(name):
    return bool(_tokens(os.path.splitext(name)[0]) & _IGNORED_TOKENS)


def _score_candidate(name, target_name, title_tokens):
    stem, suffix = os.path.splitext(name)
    target_stem = os.path.splitext(target_name)[0]
    name_tokens = _tokens(stem)
    overlap = name_tokens & title_tokens
    score = len(overlap) * 22
    reasons = []
    if name.casefold() == target_name.casefold():
        score += 100
        reasons.append("same filename")
    elif stem.casefold() == target_stem.casefold():
        score += 78
        reasons.append("same executable name")
    if overlap:
        reasons.append("title matches: " + ", ".join(sorted(overlap)))
    if suffix.casefold() in _ALLOWED_SUFFIXES:
        score += 6
    return score, "; ".join(reasons) or "similar executable name"


def find_relink_candidates(game, roots, *, max_depth=4, max_results=8,
                           walk=os.walk, isfile=os.path.isfile,
                           access=os.access):
    """Return ranked executable candidates under *roots* without modifying files."""

    path = os.path.expanduser(str(_get(game, "path", "") or ""))
    target_name = os.path.basename(path)
    if not target_name or not roots:
        return []
    title_tokens = _tokens(_get(game, "title", "")) or _tokens(os.path.splitext(target_name)[0])
    seen = set()
    ranked = []
    for raw_root in roots:
        root = os.path.abspath(os.path.expanduser(str(raw_root or "")))
        if not root or root in seen or not os.path.isdir(root):
            continue
        seen.add(root)
        for current, dirs, files in walk(root):
            relative = os.path.relpath(current, root)
            depth = 0 if relative == "." else len(relative.split(os.sep))
            if depth >= max_depth:
                dirs[:] = []
            for filename in files:
                if _is_ignored(filename):
                    continue
                suffix = os.path.splitext(filename)[1].casefold()
                full_path = os.path.join(current, filename)
                if suffix not in _ALLOWED_SUFFIXES and not access(full_path, os.X_OK):
                    continue
                if not isfile(full_path):
                    continue
                score, reason = _score_candidate(filename, target_name, title_tokens)
                if score < 22:
                    continue
                normalized = os.path.normcase(os.path.abspath(full_path))
                if normalized in seen:
                    continue
                seen.add(normalized)
                ranked.append(RelinkCandidate(full_path, score, reason))
    ranked.sort(key=lambda item: (-item.score, item.path.casefold()))
    return ranked[:max(0, int(max_results))]


def apply_relink_candidate(game, candidate_path, *, isfile=os.path.isfile):
    """Update a mutable game definition after an explicit relink choice."""

    path = os.path.abspath(os.path.expanduser(str(candidate_path or "")))
    if not path or not isfile(path):
        raise ValueError("The selected relink candidate is not a file.")
    if isinstance(game, dict):
        game["path"] = path
    else:
        setattr(game, "path", path)
    return game
