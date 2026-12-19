"""FY21 sound modes: one list of app buttons and surround modes.

The Marantz app's Movie, Music, Game and Pure buttons are commands only: an
SR6015 never reports which one is active, and the receiver keeps one per
input and incoming signal.  They sit in the one list with the surround
modes; the list's state always comes from the receiver, and the mode is
re-read shortly after a button so the pickers show what it chose.

The FY21 protocol can set only some surround modes directly; the rest
(Dolby Atmos / Dolby Surround, DTS Neural:X, DTS Virtual:X, Multi Ch In and
their combined forms) are only reported, and are reached by stepping with
``MSRIGHT`` as the remote's arrow key does.

Like the app, the list only offers the modes that fit the source (Dolby,
DTS or PCM, from SYSDA) and names them as the app does for that source,
e.g. the Dolby Surround upmixer is "DTS + DSur" on a DTS source.  Over
RS-232 SYSDA says "PCM" for 2.0 and 5.1 alike, so PCM gets the 5.1 list.
"""

from __future__ import annotations

from dataclasses import dataclass

# The app shows the Dolby Atmos and Dolby Surround upmixer as one choice.
DOLBY_ATMOS_DSUR = "Dolby Atmos / Dolby Surround"
NEURAL_X = "DTS Neural:X"
VIRTUAL_X = "DTS Virtual:X"
MULTI_CH_IN = "Multi Ch In"

# Source families, from SYSDA (what the decoder is playing).
DOLBY = "dolby"
DTS = "dts"
DTS_X = "dts_x"  # object-based DTS:X: no upmixers, as in the app
PCM = "pcm"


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
    DetailMode("DTS Surround", "MSDTS SURROUND"),
    DetailMode(NEURAL_X, None),
    DetailMode(VIRTUAL_X, None),
    # Multichannel PCM decoded as is (MSMULTI CH IN); no command.
    DetailMode(MULTI_CH_IN, None),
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

# The list as 0.3.0-0.3.2 knew it, to read a saved "shown" option.
LEGACY_SOUND_MODE_LIST: list[str] = [m for m in SOUND_MODE_LIST if m != MULTI_CH_IN]

# Names for the hide option, where an entry's own name is source-specific.
OPTION_LABELS: dict[str, str] = {
    DOLBY_ATMOS_DSUR: "Dolby Atmos / DSur upmixer (all sources)",
    NEURAL_X: "Neural:X upmixer (all sources)",
    VIRTUAL_X: "Virtual:X (DTS and PCM sources)",
    "Dolby Audio": "Dolby Audio (Dolby sources)",
    "DTS Surround": "DTS Surround (DTS sources)",
    MULTI_CH_IN: "Multi Ch In (PCM sources)",
}

# The order of the app's list (and of MSLEFT / MSRIGHT) inside a button,
# seen on an SR6015 for Dolby, DTS, DTS:X and PCM sources; the native decode
# (Dolby Audio, DTS Surround, Multi Ch In) sits right after Stereo.  Modes a
# source doesn't offer are skipped by the receiver.
STEP_ORDER: dict[str, int] = {
    "Stereo": 0,
    "Dolby Audio": 1,
    "DTS Surround": 1,
    MULTI_CH_IN: 1,
    DOLBY_ATMOS_DSUR: 2,
    NEURAL_X: 3,
    VIRTUAL_X: 4,
    "Multi Ch Stereo": 5,
    "Virtual": 6,
}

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
        return NEURAL_X
    if "VIRTUAL:X" in raw:
        return VIRTUAL_X
    if raw.startswith("MULTI CH IN"):
        return MULTI_CH_IN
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
        return "DTS Surround"
    return None


# Modes offered only on some sources (the rest are offered on every source).
_FAMILIES: dict[str, frozenset[str]] = {
    "Dolby Audio": frozenset({DOLBY}),
    "DTS Surround": frozenset({DTS, DTS_X}),
    MULTI_CH_IN: frozenset({PCM}),
    VIRTUAL_X: frozenset({DTS, DTS_X, PCM}),
    DOLBY_ATMOS_DSUR: frozenset({DOLBY, DTS, PCM}),
    NEURAL_X: frozenset({DOLBY, DTS, PCM}),
}

# The app's name for a mode on a source, where it differs from the entry.
_NAMES: dict[tuple[str, str], str] = {
    (DOLBY_ATMOS_DSUR, DTS): "DTS + DSur",
    (DOLBY_ATMOS_DSUR, PCM): "Multi In + DSur",
    (NEURAL_X, DOLBY): "Dolby + Neural:X",
    (NEURAL_X, DTS): "DTS + Neural:X",
    (NEURAL_X, PCM): "Multi In + Neural:X",
    (VIRTUAL_X, DTS): "DTS + Virtual:X",
    ("DTS Surround", DTS_X): "DTS:X",
    (VIRTUAL_X, DTS_X): "DTS:X + Virtual:X",
    (VIRTUAL_X, PCM): "Multi In + Virtual:X",
}
_ENTRY_BY_NAME = {name: entry for (entry, _family), name in _NAMES.items()}


def source_family(decoded: str | None, ms_raw: str | None = None) -> str | None:
    """Return the source family from SYSDA (or the mode), None if unknown."""
    for value in (decoded, ms_raw):
        if not value:
            continue
        text = value.strip().upper()
        if text.startswith(("DTS:X", "IMAX DTS:X")):
            return DTS_X
        if text.startswith(("DTS", "IMAX DTS")):
            return DTS
        if text.startswith("DOLBY"):
            return DOLBY
        if text.startswith(("PCM", "MULTI CH IN", "M CH IN")):
            return PCM
    return None


def offered(entry: str, family: str | None) -> bool:
    """Return True if the app offers this entry on this source."""
    if family is None or entry not in _FAMILIES:
        return True
    return family in _FAMILIES[entry]


def display_label(entry: str, family: str | None) -> str:
    """Return the name the app uses for a list entry on this source."""
    if family is None:
        return entry
    return _NAMES.get((entry, family), entry)


def canonical_label(name: str) -> str:
    """Map a displayed name back to its list entry."""
    return _ENTRY_BY_NAME.get(name, name)


def mode_label(raw: str | None) -> str | None:
    """Map a reported MS value to its label (the raw value if unknown)."""
    if not raw:
        return None
    return detail_label(raw) or raw.strip()
