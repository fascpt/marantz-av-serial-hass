"""Model profiles.

The original code path (``ORIGINAL``) was written for and tested on the
CINEMA 40.  The ``FY21`` profile covers the 2020 SR-series receivers
(SR5015/SR6015/SR7015/SR8015), described by the Marantz FY21 protocol
document.  Each profile runs side by side: a receiver uses exactly one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from .const import (
    BASE_QUERIES,
    OPTIONAL_SOURCES,
    PROFILE_AUTO,
    PROFILE_FY21,
    PROFILE_ORIGINAL,
    SOURCE_ALIASES,
    SOURCES,
)
from .entity_defs import NUMBERS, SELECTS, SWITCHES, SettingDef
from .protocol import Pacing

_LOGGER = logging.getLogger(__name__)

FY21_MODELS: tuple[str, ...] = ("SR5015", "SR6015", "SR7015", "SR8015")


@dataclass(frozen=True, kw_only=True)
class Profile:
    """Behaviour that differs per receiver family."""

    key: str
    # None = original fire-and-forget pacing.
    pacing: Pacing | None
    # Queries sent on every refresh besides the settings' own queries.
    base_queries: tuple[str, ...]
    # Settings created up front, key -> enabled by default.  None = the
    # original behaviour: every setting the receiver answers is discovered.
    static_settings: dict[str, bool] | None = None
    # Keys still discovered from replies (channel levels, signal sensors).
    dynamic_prefixes: tuple[str, ...] = ()
    dynamic_excluded: frozenset[str] = field(default_factory=frozenset)
    zones: bool = True
    # Input code -> default name, in display order.
    sources: dict[str, str] = field(default_factory=lambda: dict(SOURCES))
    # Inputs left out of the source list unless the user picks them.
    hidden_sources: frozenset[str] = OPTIONAL_SOURCES
    source_aliases: dict[str, str] = field(default_factory=lambda: SOURCE_ALIASES)
    # Source names reported by the receiver (SSFUN, network only).
    receiver_source_names: bool = True
    # Volume slider 100% = this display value (98 = 0..98 maps to 0..100%).
    volume_scale: float = 98.0
    # Sound mode list on the media player: label -> MS command.  The
    # original profile shows raw MS values and sends MS<label>.
    sound_modes: dict[str, str] | None = None
    sound_mode_detail: bool = False
    # Signal info (SSINF) is re-read this long after these keys change.
    info_triggers: tuple[str, ...] = ("SI", "MS", "ZM")
    info_delay: float = 3.0
    # Whether the 60 s signal info poll can be turned off in the options.
    info_poll_optional: bool = False

    def is_static(self, key: str) -> bool:
        """Return True for a setting created up front."""
        return self.static_settings is not None and key in self.static_settings

    def allows(self, key: str) -> bool:
        """Return True if this profile exposes an entity for a state key."""
        if self.static_settings is None:
            return True
        if key in self.static_settings:
            return True
        return key.startswith(self.dynamic_prefixes) and key not in (
            self.dynamic_excluded
        )

    def enabled_default(self, definition: SettingDef) -> bool:
        """Return whether a setting's entity is enabled by default."""
        if self.static_settings is not None and definition.key in self.static_settings:
            return self.static_settings[definition.key]
        return definition.enabled_default

    def static_definitions(self) -> list[SettingDef]:
        """Return the settings created up front, in table order."""
        if self.static_settings is None:
            return []
        return [
            d for d in (*SELECTS, *SWITCHES, *NUMBERS) if d.key in self.static_settings
        ]


ORIGINAL = Profile(key=PROFILE_ORIGINAL, pacing=None, base_queries=BASE_QUERIES)

# The settings an SR6015 user needs, from the FY21 protocol document.
# Everything else in entity_defs is either missing on these models (Dirac,
# Auro-3D, DAC filter, tactile transducer, dialog enhancer, IMAX ...),
# network-only (source names) or North America only (tuner).
FY21_SETTINGS: dict[str, bool] = {
    # Enabled by default: queried on every refresh.
    "PSMULTEQ": True,
    "PSDYNEQ": True,
    "PSREFLEV": True,
    "PSDYNVOL": True,
    "PSDRC": True,
    "PSTONE CTRL": True,
    "PSBAS": True,
    "PSTRE": True,
    "PSSWL": True,
    "PSLFE": True,
    "MSSMART": True,
    "STBY": True,
    "ECO": True,
    "DIM": True,
    # Disabled by default: not queried until enabled in Home Assistant.
    "PSCINEMA EQ": False,
    "PSLFC": False,
    "PSCNTAMT": False,
    "PSMDAX": False,
    "PSNEURAL": False,
    "SD": False,
    "SLP": False,
    "TR1": False,
    "TR2": False,
    "VSAUDIO": False,
    "BTTX:ONOFF": False,
}

# The SR6015's inputs as the Marantz app lists them.  AUX2 is not a separate
# input on this model (SIAUX2 selects 8K), and there is one Game input.
FY21_SOURCES: dict[str, str] = {
    "SAT/CBL": "CBL/SAT",
    "DVD": "DVD",
    "BD": "Blu-ray",
    "MPLAY": "Media Player",
    "GAME": "Game",
    "AUX1": "AUX",
    "8K": "8K",
    "TV": "TV Audio",
    "CD": "CD",
    "PHONO": "Phono",
    "TUNER": "Tuner",
    "NET": "HEOS Music",
    "BT": "Bluetooth",
}

# The Marantz app's sound mode buttons (MS commands in the FY21 document).
# Pure starts at Direct; Direct and Pure Direct are then picked in the
# sound mode detail.
FY21_SOUND_MODES: dict[str, str] = {
    "Movie": "MSMOVIE",
    "Music": "MSMUSIC",
    "Game": "MSGAME",
    "Pure": "MSDIRECT",
}

FY21 = Profile(
    key=PROFILE_FY21,
    pacing=Pacing(),
    base_queries=("PW?", "ZM?", "MV?", "MU?", "SI?", "MS?", "CV?"),
    static_settings=FY21_SETTINGS,
    # Channel levels come from CV?, signal sensors from MS?/SSINF.
    # SYSMI/SYSDA (if the receiver sends them) feed the FY21 surround mode
    # and audio input signal sensors instead of sensors of their own.
    dynamic_prefixes=("CV", "SSINF"),
    dynamic_excluded=frozenset({"CVTTR", "CVTTR:ONOFF", "SSINFAISSIG"}),
    zones=False,
    sources=FY21_SOURCES,
    # The HEOS module is what serves these; often not wanted.
    hidden_sources=frozenset({"NET", "BT"}),
    source_aliases={"CBL/SAT": "SAT/CBL"},
    receiver_source_names=False,
    volume_scale=100.0,
    sound_modes=FY21_SOUND_MODES,
    sound_mode_detail=True,
    info_triggers=("SI", "MS"),
    info_delay=2.0,
    info_poll_optional=True,
)

PROFILES: dict[str, Profile] = {p.key: p for p in (ORIGINAL, FY21)}


def is_fy21_model(model: str) -> bool:
    """Return True if a SYMO model string is an FY21 SR-series receiver."""
    normalized = model.upper().replace(" ", "")
    return any(name in normalized for name in FY21_MODELS)


def resolve_profile(option: str | None, model: str | None) -> Profile:
    """Pick the profile from the options override or the model name.

    A receiver that does not report its model (the FY21 document has no
    SYMO command) gets the FY21 profile: its paced, reduced traffic is the
    safe choice, and the original code path relies on SYMO for its own
    models anyway.
    """
    if option and option != PROFILE_AUTO and option in PROFILES:
        return PROFILES[option]
    if model is None:
        _LOGGER.info("Receiver model unknown; using the FY21 profile")
        return FY21
    return FY21 if is_fy21_model(model) else ORIGINAL
