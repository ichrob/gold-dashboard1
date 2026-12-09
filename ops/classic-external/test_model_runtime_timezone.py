"""Cold live DO timezone/restore regression, using only synthetic CI vectors."""
import json
import shutil
import sys
import tempfile
import types
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, reset_tzpath
import zoneinfo

package, vectors = map(lambda p: Path(p).resolve(), sys.argv[1:3])
sys.path.insert(0, str(package))

def offline(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise AssertionError("Unexpected external I/O")
sys.addaudithook(offline)

# Only the SDK boundary is stubbed; both model modules and timezone are real.
workers = types.ModuleType("workers")
class Base:
    def __init__(self, env=None):
        self.env = env
class Response:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}
workers.DurableObject = workers.WorkerEntrypoint = Base
workers.Response = Response
sys.modules["workers"] = workers

class Request:
    method = "POST"
    url = "https://model.internal/classic-plan"
    def __init__(self, body, version="test"):
        self.body = body
        self.headers = {"X-Bob-Classic-Model-Version": version}
    async def text(self):
        return self.body

async def verify(worker):
    env = SimpleNamespace(CF_VERSION_METADATA=SimpleNamespace(id="test"))
    assert (await worker.Default(env).fetch(Request("{}"))).status == 404
    assert (await worker.ClassicModel(env).fetch(Request("{}", "wrong"))).status == 409
    for name in ("guarded-opening", "guarded-held-valuation"):
        value = json.loads((vectors / (name + ".json")).read_text())
        body = json.dumps(dict(snapshot=value["snapshot"], observationJson=value["observationJson"]),
                          separators=(",", ":"))
        result = await worker.ClassicModel(env).fetch(Request(body))
        assert result.status == 200, (name, result.status)
        assert result.headers["X-Bob-Classic-Model-Version"] == "test"
        assert json.loads(result.body) == value["expected"]
    zone = ZoneInfo("Europe/Zurich")
    assert datetime(2026, 1, 1, tzinfo=zone).utcoffset() == timedelta(hours=1)
    assert datetime(2026, 7, 1, tzinfo=zone).utcoffset() == timedelta(hours=2)

def run_without_io(coroutine):
    # Our SDK stubs complete synchronously; no event-loop socketpair or I/O.
    try:
        coroutine.send(None)
    except StopIteration as done:
        return done.value
    else:
        coroutine.close()
        raise AssertionError("Unexpected asynchronous suspension")

original_paths = zoneinfo.TZPATH
real_mkdtemp = tempfile.mkdtemp
try:
    with tempfile.TemporaryDirectory(prefix="bob-classic-zone-test-") as directory:
        reset_tzpath([])
        ZoneInfo.clear_cache()
        with patch("zoneinfo._common.load_tzdata", side_effect=ZoneInfoNotFoundError("fixture no tzdata")):
            # The old provider build initialized a temporary file at import;
            # the runtime snapshot did not retain it. No import-time requirement.
            import classic_model_worker as worker
            try:
                ZoneInfo("Europe/Zurich")
                raise AssertionError("unexpected deploy-time initialization")
            except ZoneInfoNotFoundError:
                pass
            with patch.object(worker.tempfile, "mkdtemp", side_effect=lambda: real_mkdtemp(dir=directory)):
                run_without_io(verify(worker))
                first = Path(zoneinfo.TZPATH[0])
                assert first.parent == Path(directory)
                assert (first / "Europe" / "Zurich").is_file()
                # Cold recovery: the old runtime's temporary mount is missing.
                shutil.rmtree(first)
                ZoneInfo.clear_cache()
                run_without_io(verify(worker))
                second = Path(zoneinfo.TZPATH[0])
                assert first != second and second.parent == Path(directory)
                assert (second / "Europe" / "Zurich").is_file()
finally:
    reset_tzpath(original_paths)
    ZoneInfo.clear_cache()
print("Classic runtime missing-zone/restore: both 8-account original transitions, version and HTTP rejection passed.")
