"""FY21 sound mode details, as the Marantz app shows them.

Inside each app button (Movie, Music, Game, Pure) the receiver offers modes
that depend on the input signal.  The FY21 protocol can set only some of
them directly; the rest (Dolby Surround, DTS Neural:X, DTS Virtual:X and
their combined forms) are only reported, and are reached by stepping with
``MSRIGHT`` as the remote's arrow key does.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DetailMode:
    """A sound mode inside an app button."""

    label: str
    command: str | None  # None: only reachable by stepping


DETAIL_MODES: tuple[DetailMode, ...] = (
    DetailMode("Direct", "MSDIRECT"),
    DetailMode("Pure Direct", "MSPURE DIRECT"),
    DetailMode("Auto", "MSAUTO"),
    DetailMode("Stereo", "MSSTEREO"),
    DetailMode("Multi Ch Stereo", "MSMCH STEREO"),
    DetailMode("Virtual", "MSVIRTUAL"),
    DetailMode("Dolby Audio", "MSDOLBY DIGITAL"),
    DetailMode("Dolby Surround", None),
    DetailMode("DTS", "MSDTS SURROUND"),
    DetailMode("DTS Neural:X", None),
    DetailMode("DTS Virtual:X", None),
)
DETAIL_BY_LABEL = {mode.label: mode for mode in DETAIL_MODES}

# Most MSRIGHT steps tried before giving up on a mode.
MAX_STEPS = 10

# Reported modes that tell which app button is active.
_CATEGORY_MODES = {
    "MOVIE": "Movie",
    "MUSIC": "Music",
    "GAME": "Game",
    "DIRECT": "Pure",
    "PURE DIRECT": "Pure",
}


def detail_label(raw: str | None) -> str | None:
    """Map a reported MS value to its detail mode label (None if unknown)."""
    if not raw:
        return None
    raw = raw.strip().upper()
    if "DSUR" in raw:
        return "Dolby Surround"
    if "NEURAL:X" in raw or "NERUAL:X" in raw:  # sic, in the FY21 document
        return "DTS Neural:X"
    if "VIRTUAL:X" in raw:
        return "DTS Virtual:X"
    exact = {
        "DIRECT": "Direct",
        "PURE DIRECT": "Pure Direct",
        "AUTO": "Auto",
        "STEREO": "Stereo",
        "MCH STEREO": "Multi Ch Stereo",
        "MULTI CH STEREO": "Multi Ch Stereo",
        "VIRTUAL": "Virtual",
    }
    if raw in exact:
        return exact[raw]
    if raw.startswith("DOLBY"):
        return "Dolby Audio"
    if raw.startswith(("DTS", "IMAX DTS")):
        return "DTS"
    return None


def category_from_mode(raw: str | None) -> str | None:
    """Return the app button if the reported mode names it directly."""
    if not raw:
        return None
    return _CATEGORY_MODES.get(raw.strip().upper())
