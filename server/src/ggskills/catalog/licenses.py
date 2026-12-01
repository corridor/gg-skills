import re
from collections.abc import Mapping

OPEN_LICENSES: frozenset[str] = frozenset(
    {"MIT", "Apache-2.0", "ISC", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "MPL-2.0", "Unlicense"}
)

_HEAD_CHARS = 3000


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text[:_HEAD_CHARS]).strip().lower()


def spdx_from_text(text: str) -> str | None:
    """Recognise the opening of the licences in OPEN_LICENSES, else None."""
    t = _norm(text)
    if "apache license" in t and "version 2.0" in t:
        return "Apache-2.0"
    if "mozilla public license" in t and "2.0" in t:
        return "MPL-2.0"
    if "cc0 1.0 universal" in t:
        return "CC0-1.0"
    if "free and unencumbered software released into the public domain" in t:
        return "Unlicense"
    if "redistribution and use in source and binary forms" in t:
        return "BSD-3-Clause" if "neither the name" in t else "BSD-2-Clause"
    if t.startswith("isc license") or "permission to use, copy, modify, and/or distribute this software" in t:
        return "ISC"
    if t.startswith("mit license") or "permission is hereby granted, free of charge" in t:
        return "MIT"
    return None


def effective_license(skill_files: Mapping[str, bytes], repo_spdx: str | None) -> str | None:
    """A LICENSE* file at the skill folder root wins; if present but unrecognised the answer is None."""
    for path in sorted(skill_files):
        if "/" not in path and path.upper().startswith("LICENSE"):
            return spdx_from_text(skill_files[path].decode("utf-8", errors="replace"))
    return repo_spdx


def is_open(spdx: str | None) -> bool:
    return spdx is not None and spdx in OPEN_LICENSES
