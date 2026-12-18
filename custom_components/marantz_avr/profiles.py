"""Model profiles.

The original code path (``ORIGINAL``) was written for and tested on the
CINEMA 40.  The ``FY21`` profile covers the 2020 SR-series receivers
(SR5015/SR6015/SR7015/SR8015), described by the Marantz FY21 protocol
document.  Each profile runs side by side: a receiver uses exactly one.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging

from .const import PROFILE_AUTO, PROFILE_FY21, PROFILE_ORIGINAL
from .protocol import Pacing

_LOGGER = logging.getLogger(__name__)

FY21_MODELS: tuple[str, ...] = ("SR5015", "SR6015", "SR7015", "SR8015")


@dataclass(frozen=True, kw_only=True)
class Profile:
    """Behaviour that differs per receiver family."""

    key: str
    # None = original fire-and-forget pacing.
    pacing: Pacing | None


ORIGINAL = Profile(key=PROFILE_ORIGINAL, pacing=None)

FY21 = Profile(key=PROFILE_FY21, pacing=Pacing())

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
