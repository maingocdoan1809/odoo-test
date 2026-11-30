"""Regression: the saved scripts replayed on other environments, with results kept per workspace and environment."""
import pytest

from conftest import filled
from oqa import cli, live, regression, replays, workspace
from oqa.state import GateError
from test_evidence_replay import _saved_script, approved


@pytest.fixture
def staged(session, ws, store, monkeypatch):
    approved(session, ws)
    _saved_script(session)
    form = dict(ws, environments=[{"name": "staging", "url": "http://stg:8069", "db": "stg", "accounts": [{"profile": "Admin", "login": "stg_admin"}]}])
    workspace.save(form, store, {"Admin@staging": "stg-pw"})
    opened = []
    monkeypatch.setattr(live, "open_browser", lambda s, c, **kw: opened.append(kw.get("env")) or "Admin")
    monkeypatch.setattr(live, "run_actions", lambda browser, lines: "")
    return opened


def test_a_replay_on_an_environment_is_recorded_for_that_environment_only(session, staged):
    live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0, env="staging")
    assert staged == ["staging"]
    assert replays.status(session, "ORD-001") == "NOT RUN"                  # the session's own Replay column is the main environment's
    live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0)
    assert replays.status(session, "ORD-001") == "PASS"
    saved = regression.load("demo")
    (key,) = saved
    assert saved[key]["staging"]["latest"]["env"] == "staging" and saved[key]["main"]["latest"]["status"] == "PASS"


@pytest.mark.parametrize("headed", [False, True])
def test_replay_rewrites_saved_main_urls_for_the_selected_environment(session, staged, monkeypatch, headed):
    path = live.script_file(session, "ORD-001")
    path.write_text(path.read_text(encoding="utf-8").replace("http://localhost", "http://localhost:8069"), encoding="utf-8")
    lines = []
    monkeypatch.setattr(live, "_run", lambda *args: "")
    monkeypatch.setattr(live, "run_actions", lambda browser, code: lines.extend(code))

    def visible(session, ws, item, path, blocks, problems, run, movie, video, fresh, keep=True):
        lines.extend(fresh(line) for block in blocks for line in block["code"])
        return {"replay": "PASS"}

    monkeypatch.setattr(live, "_visible_replay", visible)
    live.replay(session, "ORD-001", headed=headed, fast=True, env="staging")

    assert any("http://stg:8069" in line for line in lines)
    assert all("http://localhost:8069" not in line for line in lines)
    assert "http://localhost:8069" in path.read_text(encoding="utf-8")


def test_an_unknown_environment_is_refused_before_a_browser_opens(session, staged):
    with pytest.raises(Exception, match="does not exist"):
        live.replay(session, "ORD-001", action_delay_ms=0, step_delay_ms=0, env="prod")
    assert staged == []


def test_regression_runs_every_script_on_the_environment_and_shows_a_matrix(session, staged, monkeypatch):
    rows = regression.run("demo", "staging", action_delay_ms=0, step_delay_ms=0)
    assert [(r["case"], r["env"], r["replay"]) for r in rows] == [("ORD-001", "staging", "PASS")]
    table = regression.matrix("demo")
    assert table["environments"] == ["main", "staging"]
    (row,) = table["scripts"]
    assert row["results"]["staging"]["status"] == "PASS" and row["results"]["main"]["status"] == "NOT RUN" and row["case_id"] == "ORD-001"

    def refuse(browser, lines):
        if any("includes" in line for line in lines):
            raise GateError("timeout waiting for Saved")
    monkeypatch.setattr(live, "run_actions", refuse)
    rows = regression.run("demo", "staging", action_delay_ms=0, step_delay_ms=0)
    assert rows[0]["replay"] == "FAIL" and regression.matrix("demo")["scripts"][0]["results"]["staging"]["status"] == "FAIL"


def test_parallel_regression_reuses_one_pool_per_worker_and_preserves_order(session, ws, monkeypatch, capsys):
    import json
    from threading import Barrier

    from oqa import replay_browser

    approved(session, ws)
    for case in ("ORD-001", "ORD-002"):
        _saved_script(session, case)
    barrier = Barrier(2)
    pools = {}

    def replay(source, case, **options):
        pools[case] = replay_browser._active.get()
        barrier.wait(timeout=10)
        if case == "ORD-002":
            replays.record(source, case, "FAIL", reason="Assertion failed", failed_step=1, env=options["env"])
            raise GateError("Assertion failed")
        replays.record(source, case, "PASS", env=options["env"])
        return {"replay": "PASS", "timing": {"total_s": 1}}

    monkeypatch.setattr(live, "replay", replay)
    command = ["regress", "--ws", session.ws, "--env", "main", "--fast", "--jobs", "2", "--json"]
    assert cli.main(command) == 1
    output = json.loads(capsys.readouterr().out)
    rows = output["runs"]

    assert [(row["case"], row["replay"]) for row in rows] == [("ORD-001", "PASS"), ("ORD-002", "FAIL")]
    assert output["metrics"]["wall_s"] >= 0
    assert set(pools) == {"ORD-001", "ORD-002"}
    assert all(isinstance(pool, replay_browser.BrowserPool) for pool in pools.values())
    assert len(set(pools.values())) == 2
    assert rows[1]["failed_step"] == 1
    assert {row["results"]["main"]["status"] for row in regression.matrix(session.ws)["scripts"]} == {"PASS", "FAIL"}

    monkeypatch.setattr(regression, "run", lambda *args, **options: rows)
    assert cli.main([*command, "--summary"]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["runs"] == [rows[1]]
    assert summary["metrics"]["cases"] == 2 and summary["metrics"]["first_pass"] == 1


def test_parallel_regression_refuses_declared_dependencies(session, ws, monkeypatch):
    from oqa.store import read_json, write_json

    approved(session, ws)
    path = session.dir / "analysis.json"
    document = read_json(path)
    document["cases"][1]["depends_on"] = ["ORD-001"]
    write_json(path, document)
    for case in ("ORD-001", "ORD-002"):
        _saved_script(session, case)
    monkeypatch.setattr(live, "replay", lambda *args, **options: pytest.fail("replay started before dependency check"))

    with pytest.raises(GateError, match="ORD-002 depends on ORD-001"):
        regression.run(session.ws, "main", jobs=2)


def test_the_command_fails_when_a_script_fails_so_a_pipeline_can_stop(session, staged, monkeypatch, capsys):
    monkeypatch.setattr(live, "run_actions", lambda browser, lines: (_ for _ in ()).throw(GateError("boom")) if any("includes" in l for l in lines) else "")
    assert cli.main(["regress", "--ws", "demo", "--env", "staging", "--json"]) == 1
    assert cli.main(["live", "replay", "all", "--ws", "demo", "--session", session.id, "--headless", "--fast"]) == 1
    assert cli.main(["regress", "--ws", "demo", "--matrix"]) == 0
    assert "FAIL" in capsys.readouterr().out


def test_path_run_scripts_are_listed_and_can_run_from_the_workspace(session, staged):
    original = live.script_file(session, "ORD-001")
    text = original.read_text(encoding="utf-8")
    with session.update() as state:
        state["channel"] = "path"
    saved = live.script_file(session, "ORD-001")
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(text, encoding="utf-8")
    original.unlink()
    (row,) = regression.matrix(session.ws)["scripts"]
    assert (row["case_id"], row["session"]) == ("ORD-001", session.id)
    assert regression.scripts(session.ws)[0]["file"] == saved
    (run,) = regression.run(session.ws, "main", action_delay_ms=0, step_delay_ms=0)
    assert (run["case"], run["replay"]) == ("ORD-001", "PASS")
    assert regression.load(session.ws)[row["key"]]["main"]["latest"]["status"] == "PASS"
    assert regression.matrix(session.ws)["scripts"][0]["results"]["main"]["status"] == "PASS"


def test_workbooks_with_the_same_name_have_independent_scripts_and_results(session, ws, tmp_path):
    from pathlib import Path
    from shutil import copyfile

    from oqa import intake
    from oqa.state import Session

    approved(session, ws)
    _saved_script(session)
    file = tmp_path / "another" / Path(session.state()["file"]).name
    file.parent.mkdir()
    copyfile(session.state()["file"], file)
    other = Session.create(session.ws, file, intake.build(file))
    approved(other, ws)
    _saved_script(other)
    assert live.script_file(session, "ORD-001") != live.script_file(other, "ORD-001")

    legacy = regression.legacy_key(session.state()["file"], "ORD-001")
    regression.record(session.ws, legacy, "main", {"status": "PASS"})
    assert {row["results"]["main"]["status"] for row in regression.matrix(session.ws)["scripts"]} == {"NOT RUN"}

    replays.record(session, "ORD-001", "PASS")
    rows = {row["session"]: row for row in regression.matrix(session.ws)["scripts"]}
    assert rows[session.id]["results"]["main"]["status"] == "PASS"
    assert rows[other.id]["results"]["main"]["status"] == "NOT RUN"


def test_the_matrix_reads_an_unambiguous_legacy_result(session, ws):
    approved(session, ws)
    _saved_script(session)
    legacy = regression.legacy_key(session.state()["file"], "ORD-001")
    regression.record(session.ws, legacy, "main", {"status": "PASS"})
    (row,) = regression.matrix(session.ws)["scripts"]
    assert row["results"]["main"]["status"] == "PASS"


def _manual_result(folder, **over):
    import json
    folder.mkdir(parents=True, exist_ok=True)
    data = {"schema": 1, "workspace": "demo", "script": regression.scripts("demo")[0]["key"], "case": "ORD-001", "env": "staging", "status": "FAIL",
            "at": "2026-11-20 10:00:00", "run_id": "rabc", "failed_step": 2, "reason": "timeout", "source": "manual", **over}
    (folder / "result.json").write_text(json.dumps(data), encoding="utf-8")
    return folder / "result.json"


def test_a_run_made_by_hand_is_imported_once_and_shows_on_the_matrix(session, staged, tmp_path, capsys):
    file = _manual_result(tmp_path / "evidence" / "run1")
    assert cli.main(["results", "import", str(tmp_path / "evidence"), "--ws", "demo"]) == 0
    assert cli.main(["results", "import", str(file), "--ws", "demo"]) == 0                  # the same run twice counts once
    latest = regression.matrix("demo")["scripts"][0]["results"]["staging"]
    assert (latest["status"], latest["failed_step"], latest["source"]) == ("FAIL", 2, "manual")
    assert len(regression.load("demo")[regression.scripts("demo")[0]["key"]]["staging"]["runs"]) == 1


@pytest.mark.parametrize("over, message", [({"env": "prod"}, "environment"), ({"status": "WAT"}, "PASS or FAIL"), ({"workspace": "other"}, "workspace"),
                                           ({"script": "x/y"}, "not a saved script")])
def test_a_result_that_cannot_be_placed_is_refused_and_nothing_is_imported(session, staged, tmp_path, over, message):
    _manual_result(tmp_path / "ok", run_id="r1", status="PASS")
    _manual_result(tmp_path / "bad", **over)
    with pytest.raises(GateError, match=message):
        regression.import_results("demo", tmp_path)
    assert regression.load("demo") == {}


@pytest.mark.parametrize("channel", [None, "path", "addin"])
def test_the_scripts_zip_tells_the_runner_which_script_and_the_runner_writes_result_json(session, ws, tmp_path, channel):
    import io, json, zipfile
    from oqa import script_bundle
    with session.update() as state:
        state["channel"] = channel
    approved(session, ws)
    _saved_script(session)
    archive = zipfile.ZipFile(io.BytesIO(script_bundle.build(session)))
    manifest = json.loads(archive.read("cases.json"))
    assert manifest["workspace"] == "demo" and manifest["cases"]["ORD-001"]["script"] == regression.scripts("demo")[0]["key"]
    assert manifest["cases"]["ORD-001"]["fixtureStem"] == "AUTO_TEST_create-order_"
    assert "ZZ_AUTOTEST_" in manifest["cases"]["ORD-001"]["fixtureSources"]
    runner = archive.read("replay.mjs").decode()
    assert "result.json" in runner and "process.exitCode = 1" in runner and "OQA_ENV" in runner
    key = manifest["cases"]["ORD-001"]["script"]
    file = _manual_result(tmp_path / "manual", script=key, env="main")
    assert regression.import_results(session.ws, file) == [{"script": key, "env": "main", "status": "FAIL"}]


def _fake_browser(monkeypatch):
    calls = []

    def run(browser, *args, **kw):
        calls.append(args)
        if args[0] == "video-start":
            from pathlib import Path
            Path(args[1]).write_bytes(b"webm")
        return ""
    monkeypatch.setattr(live, "_run", run)
    return calls


def test_video_has_a_note_and_a_chapter_per_step_and_is_kept_by_its_mode(session, staged, monkeypatch):
    calls = _fake_browser(monkeypatch)
    live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0, env="staging", video="on")
    kept = replays.latest(session, "ORD-001") or {}
    run = regression.load("demo")[regression.scripts("demo")[0]["key"]]["staging"]["latest"]
    assert run["video"].endswith(".webm") and "staging-" in run["video"]
    from pathlib import Path
    assert Path(run["video"]).is_file()
    chapters = [c[1] for c in calls if c[0] == "video-chapter"]
    assert chapters and all(text.startswith("Bước ") for text in chapters)
    assert any(c[0] == "video-stop" for c in calls) and kept == {}


def test_video_in_fail_mode_is_dropped_when_the_run_passes_and_kept_when_it_fails(session, staged, monkeypatch):
    from pathlib import Path
    _fake_browser(monkeypatch)
    live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0, env="staging", video="fail")
    key = regression.scripts("demo")[0]["key"]
    assert "video" not in regression.load("demo")[key]["staging"]["latest"]
    assert not list((Path(live.paths.workspace_dir("demo")) / "videos").rglob("*.webm"))

    def refuse(browser, lines):
        if any("includes" in line for line in lines):
            raise GateError("timeout waiting for Saved")
    monkeypatch.setattr(live, "run_actions", refuse)
    with pytest.raises(GateError):
        live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0, env="staging", video="fail")
    assert Path(regression.load("demo")[key]["staging"]["latest"]["video"]).is_file()


def test_no_video_unless_asked_and_a_fast_regression_has_none_by_default(session, staged, monkeypatch):
    calls = _fake_browser(monkeypatch)
    live.replay(session, "ORD-001", headed=False, action_delay_ms=0, step_delay_ms=0)
    assert not [c for c in calls if c[0].startswith("video")]
    with pytest.raises(GateError, match="video must be"):
        live.replay(session, "ORD-001", video="always")
    args = cli.build_parser().parse_args(["regress", "--env", "staging", "--fast"])
    assert cli.default_video(args) == "off"
    assert cli.default_video(cli.build_parser().parse_args(["regress", "--env", "staging"])) == "fail"
    assert cli.default_video(cli.build_parser().parse_args(["live", "replay", "X"])) == "off"
