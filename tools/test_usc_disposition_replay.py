"""Registry-audit replay only. The legacy child uses REFSPEC_USC_1994_POPPLER_BIN
and REFSPEC_USC_1994_ARROW_PATH for the archived Poppler 26.06 and Arrow 23.
The other extractors use the ordinary audit environment.
"""

import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from refspec.registry.usc_disposition_tables import RECODIFICATIONS, UscDispositionTables
from tools import registry_real_data_pytest_plugin as receipts
from tools import verify_registry_audit as audit
from tools.eo_roster_audit import fingerprint

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("disposition-replay")
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    measured = {}
    for rec in RECODIFICATIONS:
        if rec.source_url in measured:
            continue
        name = Path(rec.source_url).name
        raw = (ROOT / (rec.source_local_path or f"{rec.artifact}/{name}")).read_bytes()
        measured[rec.source_url] = fingerprint(raw)
        assert measured[rec.source_url] == {"sha256": rec.source_digest, "byteLength": rec.source_bytes}
        (pdfs / name).write_bytes(raw)

    # Each extractor verifies its inputs. The batch writes six tables, including
    # Title 49 positive law. The original Title 49 front matter uses its own writer.
    by_name = {rec.name: rec for rec in RECODIFICATIONS}
    batch = ROOT / by_name["title-10-1994"].artifact / "scripts/extract_disposition_tables.py"
    subprocess.run([sys.executable, batch, "--pdf-dir", pdfs, "--out-dir", tmp_path], check=True)
    for name in ("title-31-1982", "title-46-2006", "title-49-1994"):
        rec = by_name[name]
        scripts = ROOT / rec.artifact / "scripts"
        env = os.environ.copy()
        if name == "title-49-1994":
            for override, target in (
                ("REFSPEC_USC_1994_POPPLER_BIN", "PATH"), ("REFSPEC_USC_1994_ARROW_PATH", "PYTHONPATH"),
            ):
                if override in env:
                    env[target] = os.pathsep.join(filter(None, (env[override], env.get(target))))
            command = [scripts / "extract_disposition_table.py"]
        else:
            command = [scripts / "extract_disposition_tables.py", "--title", str(rec.former_title)]
        args = [pdfs / Path(rec.source_url).name, tmp_path / rec.table]
        subprocess.run([sys.executable, *command, *args], env=env, check=True)

    tables = {}
    for rec in RECODIFICATIONS:
        file = tmp_path / rec.table
        reader = UscDispositionTables.from_directory(tmp_path, recodifications=(rec,))
        first = pq.read_table(file, columns=["former_title", "former_section"]).slice(0, 1).to_pylist()[0]
        answer = reader.disposition(first["former_title"], first["former_section"])
        assert answer.recodification == rec.name and answer.rows
        tables[rec.table] = {
            "pdf": measured[rec.source_url],
            "tableSha256": fingerprint(file.read_bytes())["sha256"],
            "lookup": [answer.former_title, answer.former_section, len(answer.rows)],
        }
    return tables


def test_replay_printed_tables(replay, pytestconfig):
    pytestconfig.stash[receipts.USC_DISPOSITION_REPLAY] = replay


def test_gate_refuses_incomplete_or_detached_replay(replay):
    module = "usc_disposition_tables"
    source = audit.load_source_manifest(audit.DEFAULT_SOURCE_MANIFEST, ROOT)
    row = next(row for row in source["modules"] if row["module"] == module + ".py")
    receipt = {**receipts._MODULES[module], "dispositionReplay": deepcopy(replay)}
    manifest = {"modules": [row]}
    payload = {"format": "refspec-registry-execution-receipts/v1", "modules": [receipt]}
    assert audit.execution_receipt_failures(manifest, payload) == ()

    # Both Title 49 tables share a PDF. Its other lookup cannot cover this one.
    table = "usc-1994-title49-disposition.parquet"
    proof = receipt["dispositionReplay"].pop(table)
    assert any("incomplete" in f for f in audit.execution_receipt_failures(manifest, payload))
    for change in ({"pdf": {}}, {"tableSha256": ""}, {"lookup": []}):
        receipt["dispositionReplay"][table] = {**proof, **change}
        assert any(table in f for f in audit.execution_receipt_failures(manifest, payload))
    receipt["dispositionReplay"][table] = proof
    receipt["executions"] = [
        call for call in receipt["executions"] if not (
            call["function"] == "UscDispositionTables.disposition" and call["sample"]["recodification"] == "title-49-1994"
        )
    ]
    assert any(table in f for f in audit.execution_receipt_failures(manifest, payload))
