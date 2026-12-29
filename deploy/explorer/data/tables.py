"""Compatibility imports for Explorer scripts. The shared readers live in refspec.civic."""

from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.civic.counties import county_view_builder
from refspec.civic.tables import *  # noqa: F403

HERE, ROOT = EXPLORER_DATA, REPO_ROOT
_builder = county_view_builder()
VIEW_PIN, build_county_view = _builder.VIEW_PIN, _builder.build
