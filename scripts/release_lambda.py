"""Release a built zip to AWS Lambda without sending visitors to an unchecked version.

Visitors reach the function through the alias ``live``. The new code is published as a numbered
version, migrates the database and passes a health check before the alias moves to it. If the
public address then fails, the alias moves back.

The logs of a public repository are public, so failures report only the kind of error. The
details are in CloudWatch.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ALIAS = "live"

# What API Gateway sends for GET /api/health?deep=true, used to test a version directly.
HEALTH_EVENT = {
    "version": "2.0",
    "routeKey": "$default",
    "rawPath": "/api/health",
    "rawQueryString": "deep=true",
    "headers": {"host": "release-check"},
    "requestContext": {
        "http": {
            "method": "GET",
            "path": "/api/health",
            "protocol": "HTTP/1.1",
            "sourceIp": "127.0.0.1",
            "userAgent": "release-check",
        },
        "stage": "$default",
    },
    "isBase64Encoded": False,
}


class ReleaseError(RuntimeError):
    pass


def invoke(lam: Any, function: str, version: str, event: dict) -> dict:
    response = lam.invoke(
        FunctionName=function, Qualifier=version, Payload=json.dumps(event).encode()
    )
    payload = json.loads(response["Payload"].read() or b"{}")
    if response.get("FunctionError"):
        raise ReleaseError(f"version {version} raised {payload.get('errorType', 'an error')}")
    return payload


def public_health(url: str, attempts: int = 6, wait: float = 5.0) -> bool:
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                f"{url.rstrip('/')}/api/health?deep=true",
                headers={"User-Agent": "release-check"},
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                if response.status == 200:
                    return True
        except OSError:
            pass
        if attempt + 1 < attempts:
            time.sleep(wait)
    return False


def release(
    *,
    lam: Any,
    s3: Any,
    function: str,
    bucket: str,
    key: str,
    archive: Path,
    healthy: Callable[[], bool],
    note: str = "",
) -> str:
    previous = lam.get_alias(FunctionName=function, Name=ALIAS)["FunctionVersion"]

    s3.upload_file(str(archive), bucket, key)
    lam.update_function_code(FunctionName=function, S3Bucket=bucket, S3Key=key)
    lam.get_waiter("function_updated").wait(FunctionName=function)
    version = lam.publish_version(FunctionName=function, Description=note)["Version"]
    lam.get_waiter("published_version_active").wait(FunctionName=function, Qualifier=version)
    print(f"published version {version}; visitors are still on version {previous}")

    # Migrations only add things, so the running version keeps working while they apply.
    if invoke(lam, function, version, {"decisionvault_task": "migrate"}).get("exit_code") != 0:
        raise ReleaseError(f"the migration failed; visitors stay on version {previous}")
    status = invoke(lam, function, version, HEALTH_EVENT).get("statusCode")
    if status != 200:
        raise ReleaseError(
            f"health check of version {version} returned {status}; "
            f"visitors stay on version {previous}"
        )

    lam.update_alias(FunctionName=function, Name=ALIAS, FunctionVersion=version)
    if not healthy():
        lam.update_alias(FunctionName=function, Name=ALIAS, FunctionVersion=previous)
        raise ReleaseError(f"the public health check failed; moved back to version {previous}")
    print(f"visitors are now on version {version}")
    return version


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()

    import boto3

    commit = os.environ.get("GITHUB_SHA", "manual")[:12]
    url = os.environ["APP_URL"]
    try:
        release(
            lam=boto3.client("lambda"),
            s3=boto3.client("s3"),
            function=os.environ["LAMBDA_FUNCTION"],
            bucket=os.environ["DEPLOY_BUCKET"],
            key=f"ci/decisionvault-{commit}.zip",
            archive=args.archive,
            healthy=lambda: public_health(url),
            note=commit,
        )
    except ReleaseError as error:
        sys.exit(f"Release stopped: {error}")
    except Exception as error:  # AWS messages can name accounts and resources.
        sys.exit(f"Release stopped: {type(error).__name__}")


if __name__ == "__main__":
    main()
