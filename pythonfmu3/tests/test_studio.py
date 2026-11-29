"""Tests for PythonFMU3 Studio (pythonfmu3 studio): the worker and the HTTP API."""
import json
import shutil
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from pythonfmu3.builder import FmuBuilder
from pythonfmu3.studio import server as studio
from pythonfmu3.studio.server import TEMPLATE_INFO, TEMPLATES, run_worker

HERE = Path(__file__).parent


def worker(command, **kwargs):
    response = run_worker(dict(kwargs, command=command), HERE)
    assert response["ok"], response.get("traceback") or response.get("error")
    return response["result"]


@pytest.mark.parametrize("template", sorted(TEMPLATE_INFO))
def test_templates_are_clean_models(template):
    result = worker("analyze", path=str(TEMPLATES / f"{template}.py"))
    problems = [c for c in result["checks"] if c["level"] != "ok"]
    assert not problems, problems
    assert result["interfaces"]


def test_analyze_reports_variables_and_problems(tmp_path):
    script = tmp_path / "bad.py"
    script.write_text(
        "from pythonfmu3 import Fmi3Slave, Fmi3Causality, Float64, Int32\n"
        "class Bad(Fmi3Slave):\n"
        "    author = 'class level'\n"
        "    def __init__(self, **kwargs):\n"
        "        super().__init__(**kwargs)\n"
        "        self.register_variable(Float64('u', causality=Fmi3Causality.input))\n"   # no attribute yet
        "        self.u = 1.0\n"
        "        self.n = 0\n"
        "        self.register_variable(Int32('n', causality=Fmi3Causality.output))\n"
        "    def do_step(self, t, dt):\n"
        "        return True\n"
    )
    result = worker("analyze", path=str(script))
    titles = " | ".join(c["title"] for c in result["checks"])
    assert "Independent variable" in titles
    assert "u: not settable" in titles
    assert "n: variability" in titles
    assert "Class attribute 'author' is ignored" in titles
    assert [v["name"] for v in result["variables"]] == ["u", "n"]
    assert "<ModelVariables>" in result["xml"]


def test_simulate_cosimulation_and_model_exchange():
    cs = worker("simulate", path=str(TEMPLATES / "dahlquist.py"), interface="cs", stopTime=1.0, stepSize=0.1)
    assert cs["series"]["x"][-1] == pytest.approx(0.9 ** 10)            # explicit Euler in do_step
    me = worker("simulate", path=str(TEMPLATES / "dahlquist.py"), interface="me", stopTime=1.0, stepSize=0.1)
    assert me["series"]["x"][-1] == pytest.approx(0.36787944, rel=1e-6)  # exp(-1), RK4
    ball = worker("simulate", path=str(TEMPLATES / "bouncing_ball.py"), stopTime=1.0, stepSize=0.01)
    assert ball["events"][0]["t"] == pytest.approx((2 / 9.81) ** 0.5, rel=1e-6)


def test_simulate_uses_start_values():
    result = worker("simulate", path=str(TEMPLATES / "signal_generator.py"), stopTime=1.0, stepSize=0.25,
                    startValues={"mode": 2, "amplitude": 3})
    assert max(result["series"]["y"]) <= 3.0 and min(result["series"]["y"]) >= -3.0
    assert result["series"]["y"][1] == pytest.approx(3 * (2 * 0.125 - 1))


@pytest.mark.skipif(not FmuBuilder.has_binary(), reason="needs the compiled wrapper")
def test_build_and_inspect(tmp_path):
    script = tmp_path / "pid.py"
    shutil.copy(TEMPLATES / "pid_controller.py", script)
    built = worker("build", path=str(script), dest=str(tmp_path / "out"))
    assert Path(built["fmu"]).exists() and built["platforms"]
    info = worker("inspect", path=built["fmu"])
    assert info["modelName"] == "PIDController"
    assert info["fmiVersion"] == "3.0" and info["interfaces"] == ["CoSimulation"]
    assert not info["problems"]
    assert {v["name"] for v in info["variables"]} >= {"setpoint", "measurement", "output", "Kp"}


@pytest.fixture()
def app(tmp_path):
    shutil.copy(TEMPLATES / "dahlquist.py", tmp_path / "model.py")
    httpd = studio.serve(tmp_path, port=0, open_browser=False)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd, tmp_path
    httpd.shutdown()
    httpd.server_close()


def call(httpd, path, body=None, token=True, host=None):
    port = httpd.server_address[1]
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("X-Studio-Token", httpd.studio_state.token)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def test_api_requires_token_and_local_host(app):
    httpd, _ = app
    assert call(httpd, "/api/env", token=False)[0] == 403
    assert call(httpd, "/api/env", host="attacker.example")[0] == 403
    status, body = call(httpd, "/api/env")
    assert status == 200 and json.loads(body)["ok"]


def test_api_stays_inside_the_workspace(app):
    httpd, _ = app
    assert call(httpd, "/api/file?path=../outside.py")[0] == 400
    assert call(httpd, "/api/file", {"path": "../escape.py", "content": "x"})[0] == 400


def test_api_round_trip(app):
    httpd, ws = app
    status, body = call(httpd, "/api/files")
    assert [f["path"] for f in json.loads(body)["result"]] == ["model.py"]
    status, body = call(httpd, "/api/file?path=model.py")
    content = json.loads(body)["result"]["content"]
    assert "class Dahlquist" in content
    assert call(httpd, "/api/file", {"path": "model.py", "content": content.replace("k: float = Parameter(1.0)", "k: float = Parameter(2.0)")})[0] == 200
    status, body = call(httpd, "/api/analyze", {"path": "model.py"})
    k = next(v for v in json.loads(body)["result"]["variables"] if v["name"] == "k")
    assert k["start"] == 2.0
    status, body = call(httpd, "/api/templates/use", {"id": "thermostat", "name": "room.py"})
    assert json.loads(body)["result"]["path"] == "room.py" and (ws / "room.py").exists()
    assert call(httpd, "/api/templates/use", {"id": "thermostat", "name": "room.py"})[0] == 400   # no overwrite


def test_static_page_is_served(app):
    httpd, _ = app
    status, body = call(httpd, "/", token=False)
    assert status == 200 and b"PythonFMU3 Studio" in body
    assert call(httpd, "/../server.py", token=False)[0] == 404


def test_read_csv_expands_fmusim_arrays_and_booleans(tmp_path):
    from pythonfmu3.studio import worker as w
    csv_file = tmp_path / "r.csv"
    csv_file.write_text("time,T,on,x\n0,1 2 3,true,0.5\n1,4 5 6,false,1.5\n")
    w._MAX_ARRAY_ELEMENTS = 16
    times, series = w._read_csv(csv_file)
    assert times == [0.0, 1.0]
    assert series["T[3]"] == [3.0, 6.0] and "T" not in series
    assert series["on"] == [1.0, 0.0] and series["x"] == [0.5, 1.5]


def test_strict_start_values():
    from pythonfmu3.studio import worker as w
    path = TEMPLATES / "pid_controller.py"
    lenient = w.simulate_python({"path": str(path), "stopTime": 0.1, "stepSize": 0.05, "startValues": {"nope": 1}})
    assert lenient["time"]
    with pytest.raises(ValueError, match="Unknown variable 'nope'"):
        w.simulate_python({"path": str(path), "stopTime": 0.1, "stepSize": 0.05, "startValues": {"nope": 1},
                           "strictStartValues": True})


def test_api_templates_and_simulate(app):
    httpd, _ = app
    status, body = call(httpd, "/api/templates")
    items = json.loads(body)["result"]
    assert status == 200 and {i["id"] for i in items} == set(TEMPLATE_INFO)
    assert all(i["title"] and i["interface"] and i["categories"] for i in items)
    status, body = call(httpd, "/api/simulate", {"path": "model.py", "stopTime": 0.5, "stepSize": 0.1})
    result = json.loads(body)["result"]
    assert status == 200 and result["time"][-1] == pytest.approx(0.5)
    assert call(httpd, "/api/nothing")[0] == 404
    assert call(httpd, "/api/templates/use", {"id": "no-such-template"})[0] == 400
    assert call(httpd, "/api/file?path=model.py")[0] == 200
    (httpd.studio_state.workspace / "notes.txt").write_text("x")
    assert call(httpd, "/api/file?path=notes.txt")[0] == 400       # only .py in the editor
    assert call(httpd, "/api/file", {"path": "notes.txt", "content": "x"})[0] == 400


@pytest.mark.skipif(not FmuBuilder.has_binary(), reason="needs the compiled wrapper")
def test_api_build_download_and_inspect(app):
    httpd, ws = app
    status, body = call(httpd, "/api/build", {"path": "model.py"})
    built = json.loads(body)
    assert status == 200 and built["ok"], built
    fmu_rel = built["result"]["fmu"]
    assert not Path(fmu_rel).is_absolute() and (ws / fmu_rel).exists()
    assert httpd.studio_state.last_build["model.py"] == fmu_rel

    # the build shows up in the file list and downloads byte for byte
    status, body = call(httpd, "/api/files")
    assert fmu_rel in [f["path"] for f in json.loads(body)["result"]]
    status, data = call(httpd, f"/api/download?path={fmu_rel}")
    assert status == 200 and data == (ws / fmu_rel).read_bytes()
    assert call(httpd, "/api/download?path=model.py")[0] == 400     # only FMUs

    # inspect by workspace path ...
    status, body = call(httpd, "/api/inspect", {"path": fmu_rel})
    info = json.loads(body)["result"]
    assert status == 200 and info["fmiVersion"] == "3.0" and not info["problems"]

    # ... and by upload, with an unsafe file name
    port = httpd.server_address[1]
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/inspect?name=../../evil%20name.fmu", method="POST",
        data=(ws / fmu_rel).read_bytes(), headers={"X-Studio-Token": httpd.studio_state.token,
                                                   "Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=120) as res:
        uploaded = json.loads(res.read())
    assert uploaded["ok"] and uploaded["result"]["modelName"] == info["modelName"]
    stored = list(httpd.studio_state.uploads.rglob("*.fmu"))
    assert len(stored) == 1 and httpd.studio_state.uploads in stored[0].parents
    assert stored[0].parent.parent == httpd.studio_state.uploads   # no path escape
    assert "/" not in stored[0].name and " " not in stored[0].name


def test_cli_parser_and_missing_folder(tmp_path):
    import argparse
    parser = argparse.ArgumentParser()
    studio.create_command_parser(parser)
    args = vars(parser.parse_args([str(tmp_path), "--port", "0", "--no-browser"]))
    assert args["no_browser"] and args["port"] == 0 and args["execute"] is studio.main
    with pytest.raises(SystemExit, match="is not a folder"):
        studio.main(str(tmp_path / "missing"), no_browser=True)


def test_an_edited_model_is_reloaded_not_read_from_stale_bytecode(tmp_path):
    """Python's bytecode cache keys on the file's mtime (whole seconds) and size, so an edit that
    keeps the size within the same second used to load the old code (seen as stale simulations
    after an agent's edit_model)."""
    from pythonfmu3.studio import worker as w
    path = tmp_path / "gain.py"
    model = ("from pythonfmu3 import Fmi3Slave, Output\n\n"
             "class Gain(Fmi3Slave):\n    y: float = Output({})\n\n"
             "    def do_step(self, t, dt):\n        return True\n")
    path.write_text(model.format("2.0"))
    assert w.instantiate(w.load_model_class(path), path).y == 2.0
    path.write_text(model.format("4.0"))                      # same size, same second
    assert w.instantiate(w.load_model_class(path), path).y == 4.0
