"""Two processes that find the same scope over its size levels at once record each alert once: the
remembered state is read under the write lock (#283)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from strata.migrator import run_migrations
from strata.record_store import RecordStore

# Each process stops just before its first write of the state, so after its read of it, until the
# other has got as far. When the read is under the write lock the other cannot get there, so the
# wait has an end.
_PROCESS = """
import sys, time
from pathlib import Path
from strata.record_store import RecordStore

db, root, me, other = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4]

def wait_for(name, seconds):
    until = time.monotonic() + seconds
    while not (root / name).exists() and time.monotonic() < until:
        time.sleep(0.001)

def before(statement):
    if "INSERT INTO directive_size_state" in statement and not (root / f"read{me}").exists():
        (root / f"read{me}").write_text("")
        wait_for(f"read{other}", 1.5)

store = RecordStore(db)
store._conn.set_trace_callback(before)
(root / f"ready{me}").write_text("")
wait_for(f"ready{other}", 30)
print(",".join(store.note_directive_size(
    "g_a", words=450, oldest_ids=["c_1"], warn=300, alert=400
)))
"""


@pytest.mark.parametrize("already_over_warn", [False, True])
def test_two_processes_crossing_at_once_record_each_alert_once(
    tmp_path: Path, already_over_warn: bool
) -> None:
    db = str(tmp_path / "s.db")
    run_migrations(db)
    earlier = []
    if already_over_warn:
        with RecordStore(db) as store:
            earlier = store.note_directive_size(
                "g_a", words=350, oldest_ids=["c_1"], warn=300, alert=400
            )
    running = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _PROCESS, db, str(tmp_path), me, other],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for me, other in (("1", "2"), ("2", "1"))
    ]
    done = [(p, *p.communicate(timeout=60)) for p in running]
    # A size-alert write that fails is only logged, so a clean stderr says that neither failed.
    assert [(p.returncode, err) for p, _out, err in done] == [(0, "")] * 2

    with RecordStore(db) as store:
        kinds = [event["kind"] for event in store.list_metric_events(scope_id="g_a")]
        still_open = [alert["level"] for alert in store.list_open_size_alerts()]
    assert kinds == ["directive_size_warn", "directive_size_alert"]
    said = [kind for _p, out, _err in done for kind in out.strip().split(",") if kind]
    assert earlier + said == kinds  # and only the process that wrote a row says so
    assert still_open == ["alert", "warn"]
