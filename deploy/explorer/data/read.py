"""Compatibility imports for Explorer scripts. The shared readers live in refspec.civic."""

from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.civic.laws import *  # noqa: F403
from refspec.civic.records import *  # noqa: F403

HERE, ROOT = EXPLORER_DATA, REPO_ROOT
