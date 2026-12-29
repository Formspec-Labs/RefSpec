"""Compatibility imports for Explorer scripts. The shared readers live in refspec.civic."""

from refspec.civic.cfr import REPO_ROOT
from refspec.civic.crosswalks import *  # noqa: F403
from refspec.civic.crosswalks import (  # noqa: F401
    HELD_SOURCES,
    HELD_TAS,
    OPM_TWINS,
    SHARED_CGAC,
    _alias_keys,
    name_key,
)

ROOT = REPO_ROOT
