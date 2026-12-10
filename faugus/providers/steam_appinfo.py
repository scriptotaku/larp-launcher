"""Read conservative app types from Steam's local v42 appinfo shard index.

Format reference: https://github.com/xPaw/SteamAppInfo#shard-files-version-42
Other versions, corrupt files, prerelease records and ambiguous types are
deliberately left unknown for manual review. No network access is performed.
"""
from pathlib import Path
import struct
import zlib

_HEADER = struct.Struct("<11I")
_ENTRY = struct.Struct("<4I")
_TYPES = {1: "game", 2: "application", 4: "tool"}
_MAX_INDEX_AND_STRINGS = 64 * 1024 * 1024


def shard_index(app_id):
    value = int(app_id) & 0xffffffff
    value ^= value >> 16
    value = (value * 0x85ebca6b) & 0xffffffff
    value ^= value >> 13
    value = (value * 0xc2b2ae35) & 0xffffffff
    return (value ^ (value >> 16)) & 0xff


def _read_shard(path, expected_shard, wanted):
    try:
        with Path(path).open("rb") as source:
            header = source.read(_HEADER.size)
            if len(header) != _HEADER.size:
                return {}
            magic, universe, shard, shard_count, count, index_size, _string_count, strings_size, data_size, index_crc, header_crc = _HEADER.unpack(header)
            total = index_size + strings_size
            if (magic != 0x0756442a or universe != 1 or shard != expected_shard or shard_count != 256
                    or total > _MAX_INDEX_AND_STRINGS or count > 1000000
                    or zlib.crc32(header[:-4]) != header_crc):
                return {}
            indexed = source.read(total)
            if (len(indexed) != total or zlib.crc32(indexed) != index_crc
                    or Path(path).stat().st_size < _HEADER.size + total + data_size):
                return {}
    except (OSError, ValueError, struct.error):
        return {}
    result = {}
    offset = 0
    for _ in range(count):
        if offset + _ENTRY.size > index_size:
            return {}
        app_id, data_offset, entry_size, summary_size = _ENTRY.unpack_from(indexed, offset)
        summary = offset + _ENTRY.size
        next_offset = summary + summary_size
        if summary_size < 41 or next_offset > index_size or entry_size < 20 or data_offset + entry_size > data_size:
            return {}
        prerelease = indexed[summary + 16]
        kind = _TYPES.get(struct.unpack_from("<I", indexed, summary + 37)[0])
        if str(app_id) in wanted and prerelease == 0 and kind:
            result[str(app_id)] = kind
        offset = next_offset
    if offset != index_size:
        return {}
    return result


def read_local_app_types(roots, app_ids):
    wanted = {str(value) for value in app_ids
              if str(value).isascii() and str(value).isdigit() and len(str(value)) <= 10
              and int(value) <= 0xffffffff}
    by_shard = {}
    for app_id in wanted:
        by_shard.setdefault(shard_index(app_id), set()).add(app_id)
    found, ambiguous = {}, set()
    for root in roots:
        for shard, ids in by_shard.items():
            path = Path(root) / "appcache" / "appinfo" / f"appinfo_{shard:02x}.vdf"
            for app_id, kind in _read_shard(path, shard, ids).items():
                if app_id in found and found[app_id] != kind:
                    ambiguous.add(app_id)
                else:
                    found[app_id] = kind
    return {key: value for key, value in found.items() if key not in ambiguous}
