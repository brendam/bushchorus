"""Tests for the steps run_all.main() runs for each profile."""
from __future__ import annotations

import io
import os
import sys

import pytest

import config
import run_all
import runlog


@pytest.fixture
def steps(monkeypatch, neutral_deployments, tmp_path):
    """The (script, args) of each step main() would run, with the location and staleness
    checks stubbed out and a store present for every profile but `frogs`."""
    calls = []
    store = tmp_path / "detections.sqlite"
    store.touch()
    os.utime(store, (0, 0))
    monkeypatch.setattr(config, "db_path", lambda profile: (
        tmp_path / "absent.sqlite" if profile == "frogs" else store))
    monkeypatch.setattr(run_all, "run", lambda script, *a: calls.append((script, a)) or 0)
    monkeypatch.setattr(run_all.location, "require_locations", lambda *a, **k: None)
    monkeypatch.setattr(run_all.staleness, "check_profiles", lambda profiles: {})
    monkeypatch.setattr(config, "FROG_SKIP_DEPLOYMENTS", [])
    monkeypatch.setattr(runlog, "LOG_DIR", tmp_path / "logs")
    return calls


def _main(monkeypatch, *argv) -> int:
    monkeypatch.setattr(sys, "argv", ["run_all.py", "--skip-free-disk", *argv])
    with pytest.raises(SystemExit) as e:
        run_all.main()
    code = e.value.code
    assert isinstance(code, int)
    return code


def test_each_profile_runs_analysis_results_and_report_then_one_reconcile(steps, monkeypatch):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    assert _main(monkeypatch, "--profiles", "birds", "perch", "--no-resources") == 0
    assert [(s, a[1]) for s, a in steps[:-1]] == [
        ("step02_run_birdnet.py", "birds"), ("step03_aggregate.py", "birds"),
        ("step05_report.py", "birds"),
        ("step02_run_birdnet.py", "perch"), ("step03_aggregate.py", "perch"),
        ("step05_report.py", "perch")]
    assert steps[-1] == ("step11_reconcile_reviews.py", ())
    ids = [d["id"] for d in config.DEPLOYMENTS]
    assert all(i in steps[0][1] for i in ids)


def test_files_of_reaches_each_profile_s_analysis(steps, monkeypatch):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    _main(monkeypatch, "--profiles", "birdnet3", "frogs", "--files-of", "birds",
          "--no-resources")
    step02 = [a for s, a in steps if s == "step02_run_birdnet.py"]
    assert len(step02) == 2
    assert all(a[a.index("--files-of") + 1] == "birds" for a in step02)


def test_a_profile_whose_classifier_file_is_missing_is_skipped(steps, monkeypatch, capsys):
    monkeypatch.setattr(config, "classifier_file_missing",
                        lambda prof: prof is config.get_profile("frogs"))
    _main(monkeypatch, "--profiles", "birds", "frogs", "--no-resources")
    assert {a[1] for s, a in steps if a} == {"birds"}
    assert "SKIP profile 'frogs'" in capsys.readouterr().out


def test_the_resource_steps_follow_the_report_unless_no_resources(steps, monkeypatch):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    _main(monkeypatch, "--profiles", "birds", "--refresh")
    assert [s for s, a in steps] == [
        "step02_run_birdnet.py", "step03_aggregate.py", "step05_report.py",
        "step06_reference_calls.py", "step08_species_photos.py",
        "step10_conservation_status.py", "step11_reconcile_reviews.py"]
    assert "--refresh" in steps[5][1]


def test_a_failed_step_sets_the_exit_status(steps, monkeypatch):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    monkeypatch.setattr(run_all, "run",
                        lambda script, *a: 1 if script == "step03_aggregate.py" else 0)
    assert _main(monkeypatch, "--profiles", "birds", "--no-resources") == 1


def test_a_profile_with_no_store_after_aggregation_warns_and_is_not_a_failure(
        steps, monkeypatch, capsys):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    assert _main(monkeypatch, "--profiles", "frogs", "birds") == 0
    assert [(s, a[1]) for s, a in steps if a and a[1] == "frogs"] == [
        ("step02_run_birdnet.py", "frogs"), ("step03_aggregate.py", "frogs")]
    assert ("step05_report.py", "birds") in [(s, a[1]) for s, a in steps if a]
    assert "WARNING: frogs found no detections" in capsys.readouterr().out


def test_a_store_step03_did_not_rewrite_is_named_as_an_earlier_run_s(steps, monkeypatch,
                                                                    capsys):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    assert _main(monkeypatch, "--profiles", "birds", "--no-resources") == 0
    out = capsys.readouterr().out
    assert "WARNING: birds found no detections" in out and "an earlier run" in out
    assert ("step05_report.py", "birds") in [(s, a[1]) for s, a in steps if a]


def test_a_store_step03_rewrote_gives_no_warning(steps, monkeypatch, capsys):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)

    def run(script, *a):
        steps.append((script, a))
        if script == "step03_aggregate.py":
            config.db_path("birds").write_bytes(b"rebuilt")
        return 0
    monkeypatch.setattr(run_all, "run", run)
    assert _main(monkeypatch, "--profiles", "birds", "--no-resources") == 0
    assert "WARNING" not in capsys.readouterr().out


def test_the_run_log_holds_what_main_and_its_steps_print(steps, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    monkeypatch.setattr(run_all, "run", lambda script, *a: run_all.run_command(
        [sys.executable, "-c", f"import sys; print('out {script}'); "
                               f"print('err {script}', file=sys.stderr)"]))
    assert _main(monkeypatch, "--profiles", "frogs", "--no-resources") == 0
    logs = list((tmp_path / "logs").glob("run_all_*.log"))
    assert len(logs) == 1
    text = logs[0].read_text()
    assert "out step03_aggregate.py" in text and "err step03_aggregate.py" in text
    assert "WARNING: frogs found no detections" in text and "All done." in text
    out = capsys.readouterr().out
    assert "out step03_aggregate.py" in out and str(logs[0]) in out
    assert not isinstance(sys.stdout, runlog.Tee)


def test_a_failed_analysis_is_not_reported_as_no_detections(steps, monkeypatch, capsys):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    monkeypatch.setattr(run_all, "run",
                        lambda script, *a: 1 if script == "step02_run_birdnet.py" else 0)
    assert _main(monkeypatch, "--profiles", "frogs", "birds", "--no-resources") == 1
    out = capsys.readouterr().out
    assert "found no detections" not in out
    assert "WARNING: the frogs analysis failed, so no results were written for it" in out
    assert "WARNING: the birds analysis failed. The results are from an earlier run" in out


def test_symbols_a_step_prints_reach_the_log_on_a_console_without_them(steps, monkeypatch,
                                                                       tmp_path):
    monkeypatch.setattr(config, "classifier_file_missing", lambda prof: False)
    monkeypatch.setattr(run_all, "run", lambda script, *a: run_all.run_command(
        [sys.executable, "-c", "import sys; print('\u2713 utf8', sys.flags.utf8_mode)"]))
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    assert _main(monkeypatch, "--profiles", "birds", "--no-resources") == 0
    log, = (tmp_path / "logs").glob("run_all_*.log")
    assert "\u2713 utf8 1" in log.read_text(encoding="utf-8")
    console.flush()
    assert b"? utf8 1" in console.buffer.getvalue()  # type: ignore[attr-defined]
