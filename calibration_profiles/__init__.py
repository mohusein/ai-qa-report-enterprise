"""Versioned, program-isolated calibration profiles."""

from .debt import PROFILE_V2, PROFILE_V3
from .magnolia import PROFILE as MAGNOLIA_PROFILE
from .va import PROFILE as VA_PROFILE
from .base import Profile

PROFILES = {
    VA_PROFILE.program: VA_PROFILE,
    "DEBT": PROFILE_V3,
    MAGNOLIA_PROFILE.program: MAGNOLIA_PROFILE,
}

DEBT_PROFILES = {
    PROFILE_V2.version: PROFILE_V2,
    PROFILE_V3.version: PROFILE_V3,
}

def get_profile(program: str, version: str | None = None) -> Profile:
    if program == "DEBT" and version is not None:
        return DEBT_PROFILES[version]

    return PROFILES[program]

