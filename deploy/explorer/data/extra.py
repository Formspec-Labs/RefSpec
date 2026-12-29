"""Compatibility imports for Explorer scripts. The shared readers live in refspec.civic."""

from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.civic.counties import COUNTIES as COUNTIES
from refspec.civic.counties import read_counties as read_counties
from refspec.civic.extra import *  # noqa: F403

HERE, ROOT = EXPLORER_DATA, REPO_ROOT
