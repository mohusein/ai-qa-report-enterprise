"""Versioned, program-isolated calibration profiles."""

from .debt import PROFILE as DEBT_PROFILE
from .idrdebt import PROFILE as IDRDEBT_PROFILE
from .magnolia import PROFILE as MAGNOLIA_PROFILE
from .va import PROFILE as VA_PROFILE

PROFILES = {p.program: p for p in (VA_PROFILE, DEBT_PROFILE, IDRDEBT_PROFILE, MAGNOLIA_PROFILE)}
