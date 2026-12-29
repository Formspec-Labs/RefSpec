"""Compatibility imports for Explorer scripts. The shared readers live in refspec.civic."""

if __name__ == "__main__":
    # Keep "python cfr.py check" usable without installing the project.
    import runpy
    from pathlib import Path

    runpy.run_path(str(Path(__file__).resolve().parents[3] / "src/refspec/civic/cfr.py"), run_name="__main__")
else:
    from refspec.civic.cfr import *  # noqa: F403
    from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT

    HERE, ROOT = EXPLORER_DATA, REPO_ROOT
