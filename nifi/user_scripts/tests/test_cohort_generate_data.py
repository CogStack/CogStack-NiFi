import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "nifi/user_scripts/processors/cogstack_cohort_generate_data.py"

# NiFi runs the script on Linux, where worker processes are forked.
RUN_WITH_FORK = (
    "import multiprocessing, runpy, sys; multiprocessing.set_start_method('fork'); "
    "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
)

CUI = "22298006"


def _annotation(docid: str, timestamp: str) -> dict:
    return {
        "meta.docid": docid,
        "nlp.cui": CUI,
        "timestamp": timestamp,
        "nlp.meta_anns": {
            "Subject": {"value": "Patient"},
            "Presence": {"value": "True"},
            "Time": {"value": "Recent"},
        },
    }


def _epoch(timestamp: str) -> int:
    return int(round(datetime.fromisoformat(timestamp).timestamp()))


def _read_jsonl(path: Path) -> dict:
    merged: dict = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        merged.update(json.loads(line))
    return merged


class TestCohortGenerateData(unittest.TestCase):
    def test_annotation_maps_hold_counts_and_first_mention(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            patients = [
                {"patient": "p1", "docid": "d1", "gender": "F", "birthdate": "1980-01-01"},
                {"patient": "p2", "docid": "d2", "gender": "M", "birthdate": "1975-06-15"},
            ]
            (data / "pts_1.json").write_text(json.dumps(patients))
            # Two chunks per file with cpu_threads=2, and two files, so both merges run.
            (data / "anns_1.json").write_text(json.dumps([
                _annotation("d1", "2020-01-01T00:00:00+00:00"),
                _annotation("d1", "2020-03-01T00:00:00+00:00"),
            ]))
            (data / "anns_2.json").write_text(json.dumps([
                _annotation("d1", "2022-06-01T00:00:00+00:00"),
                _annotation("d2", "2021-01-01T00:00:00+00:00"),
            ]))

            env = dict(os.environ, PYTHONPATH=str(ROOT), NIFI_USER_SCRIPT_LOGS_DIR=folder)
            subprocess.run(
                [
                    sys.executable, "-c", RUN_WITH_FORK, str(SCRIPT),
                    "cpu_threads=2",
                    f"input_folder_path={folder}",
                    f"output_folder_path={folder}",
                    "input_patient_record_file_name_pattern=pts_",
                    "input_annotations_records_file_name_pattern=anns_",
                ],
                cwd=ROOT, env=env, check=True, timeout=120,
            )

            self.assertEqual(_read_jsonl(data / "cui2ptt_pos.jsonl"), {CUI: {"p1": 3, "p2": 1}})
            self.assertEqual(
                _read_jsonl(data / "cui2ptt_tsp.jsonl"),
                {CUI: {"p1": _epoch("2020-01-01T00:00:00+00:00"), "p2": _epoch("2021-01-01T00:00:00+00:00")}},
            )


if __name__ == "__main__":
    unittest.main()
