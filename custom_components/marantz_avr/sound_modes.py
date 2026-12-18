"""FY21 sound modes: four app buttons and one surround mode list.

The Marantz app's Movie, Music, Game and Pure buttons are commands only: an
SR6015 never reports which one is active, and the receiver keeps one per
input and incoming signal, so Home Assistant offers them as buttons, with
no state that could drift.  The surround mode the receiver reports is the
one list (with the buttons in it too), and its state always comes from the
receiver.

The FY21 protocol can set only some surround modes directly; the rest
(Dolby Atmos / Dolby Surround, DTS Neural:X, DTS Virtual:X and their
combined forms) are
only reported, and are reached by stepping with ``MSRIGHT`` as the remote's
arrow key does.
"""

from __future__ import annotations

from dataclasses import dataclass

# The app shows the Dolby Atmos and Dolby Surround upmixer as one choice.
DOLBY_ATMOS_DSUR = "Dolby Atmos / Dolby Surround"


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
    # One entry, as in the app: MSDOLBY ATMOS for an Atmos signal, the
    # Dolby Surround upmixer (…+DSUR) otherwise.  There is no command.
    DetailMode(DOLBY_ATMOS_DSUR, None),
    DetailMode("DTS", "MSDTS SURROUND"),
    DetailMode("DTS Neural:X", None),
    DetailMode("DTS Virtual:X", None),
)
DETAIL_BY_LABEL = {mode.label: mode for mode in DETAIL_MODES}

# The Marantz app's sound mode buttons (MS commands in the FY21 document).
# Pure starts at Direct; Pure Direct is then picked in the list.
BUTTONS: dict[str, str] = {
    "Movie": "MSMOVIE",
    "Music": "MSMUSIC",
    "Game": "MSGAME",
    "Pure": "MSDIRECT",
}

# The one sound mode list (media player and the Sound mode select): Auto,
# the app buttons, then the other modes alphabetically.  Picking a button
# presses it; the state then shows the mode the receiver reports.
SOUND_MODE_LIST: list[str] = [
    "Auto",
    *BUTTONS,
    *sorted(
        (mode.label for mode in DETAIL_MODES if mode.label != "Auto"),
        key=str.lower,
    ),
]

# Most MSRIGHT steps tried before giving up on a mode.
MAX_STEPS = 10


def detail_label(raw: str | None) -> str | None:
    """Map a reported MS value to its detail mode label (None if unknown)."""
    if not raw:
        return None
    raw = raw.strip().upper()
    if "ATMOS" in raw or "DSUR" in raw:
        return DOLBY_ATMOS_DSUR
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


def mode_label(raw: str | None) -> str | None:
    """Map a reported MS value to its label (the raw value if unknown)."""
    if not raw:
        return None
    return detail_label(raw) or raw.strip()
