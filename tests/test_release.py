from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import main
from scripts import build_lambda
from scripts.build_lambda import build
from scripts.release_lambda import HEALTH_EVENT, ReleaseError, release


class FakeLambda:
    """Records the calls a release makes. Version 4 is live before it starts."""

    def __init__(self, *, migrate: dict | None = None, health: int = 200) -> None:
        self.calls: list[str] = []
        self.live = "4"
        self.migrate = {"exit_code": 0} if migrate is None else migrate
        self.health = health

    def get_alias(self, **_: object) -> dict:
        return {"FunctionVersion": self.live}

    def update_function_code(self, **_: object) -> None:
        self.calls.append("update code")

    def get_waiter(self, _: str) -> SimpleNamespace:
        return SimpleNamespace(wait=lambda **_: None)

    def publish_version(self, **_: object) -> dict:
        self.calls.append("publish 5")
        return {"Version": "5"}

    def invoke(self, *, FunctionName: str, Qualifier: str, Payload: bytes) -> dict:
        event = json.loads(Payload)
        task = "migrate" if "decisionvault_task" in event else "health"
        self.calls.append(f"{task} on {Qualifier}")
        reply = self.migrate if task == "migrate" else {"statusCode": self.health}
        response = {"Payload": io.BytesIO(json.dumps(reply).encode())}
        if "errorType" in reply:
            response["FunctionError"] = "Unhandled"
        return response

    def update_alias(self, *, FunctionVersion: str, **_: object) -> None:
        self.calls.append(f"live to {FunctionVersion}")
        self.live = FunctionVersion


def run(lam: FakeLambda, *, healthy: bool = True) -> str:
    return release(
        lam=lam,
        s3=SimpleNamespace(upload_file=lambda *_: lam.calls.append("upload")),
        function="app",
        bucket="bucket",
        key="ci/app.zip",
        archive=Path("app.zip"),
        healthy=lambda: healthy,
    )


def test_visitors_move_only_after_the_migration_and_health_check() -> None:
    lam = FakeLambda()

    assert run(lam) == "5"
    assert lam.calls == [
        "upload",
        "update code",
        "publish 5",
        "migrate on 5",
        "health on 5",
        "live to 5",
    ]


@pytest.mark.parametrize(
    "lam",
    [
        FakeLambda(migrate={"exit_code": 1}),
        FakeLambda(migrate={"errorType": "OperationalError", "errorMessage": "host db-7.example"}),
        FakeLambda(health=503),
    ],
    ids=["migration fails", "migration raises", "version unhealthy"],
)
def test_a_bad_version_never_gets_visitors(lam: FakeLambda) -> None:
    with pytest.raises(ReleaseError) as stopped:
        run(lam)

    assert lam.live == "4"
    assert "db-7" not in str(stopped.value)  # public logs must not show server details


def test_a_failing_public_address_is_rolled_back() -> None:
    lam = FakeLambda()

    with pytest.raises(ReleaseError, match="moved back to version 4"):
        run(lam, healthy=False)

    assert lam.calls[-2:] == ["live to 5", "live to 4"]


def test_the_app_accepts_the_health_check_event() -> None:
    event = {**HEALTH_EVENT, "rawQueryString": ""}  # shallow: no database in unit tests
    context = SimpleNamespace(aws_request_id="test", function_name="app")
    # A new Lambda process has an event loop to use; earlier tests may have closed this one's.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        assert main.handler(event, context)["statusCode"] == 200
    finally:
        asyncio.set_event_loop(None)
        loop.close()


@pytest.mark.skipif(
    not (main.STATIC_DIR / "assets").is_dir(), reason="the web page is not built"
)
@pytest.mark.parametrize("accept", ["gzip, br", ""])
def test_lambda_serves_the_page_script_intact(accept: str) -> None:
    script = next((main.STATIC_DIR / "assets").glob("*.js"))
    path = f"/assets/{script.name}"
    http = HEALTH_EVENT["requestContext"]["http"] | {"path": path}
    event = HEALTH_EVENT | {
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "example.test", "accept-encoding": accept},
        "requestContext": HEALTH_EVENT["requestContext"] | {"http": http},
    }
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        response = main.handler(event, SimpleNamespace(aws_request_id="t", function_name="app"))
    finally:
        asyncio.set_event_loop(None)
        loop.close()

    assert response["statusCode"] == 200
    body = response["body"]
    if accept:
        assert response["headers"]["content-encoding"] == "gzip"
        assert response["isBase64Encoded"]
        body = gzip.decompress(base64.b64decode(body)).decode()
    else:
        assert "content-encoding" not in response["headers"]
    assert body == script.read_text()


def test_packaging_stops_when_the_web_page_is_not_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_lambda, "ROOT", tmp_path)

    with pytest.raises(SystemExit, match="not built"):
        build_lambda.build(tmp_path / "app.zip", tmp_path)


def test_the_zip_holds_the_application_and_its_migrations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_lambda, "require_web_page", lambda: None)
    packages = tmp_path / "packages"
    (packages / "library" / "__pycache__").mkdir(parents=True)
    (packages / "library" / "code.py").write_text("")
    (packages / "library" / "__pycache__" / "code.pyc").write_text("")

    build(tmp_path / "app.zip", packages)

    with zipfile.ZipFile(tmp_path / "app.zip") as archive:
        names = set(archive.namelist())
    assert {"library/code.py", "app/main.py", "scripts/migrate.py"} <= names
    assert "migrations/004_run_metrics.sql" in names
    assert not any("__pycache__" in name or name.startswith("tests/") for name in names)
