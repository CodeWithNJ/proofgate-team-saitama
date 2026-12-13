"""Check an explicit ProofGate deployment and run the real FIN-001 CLI."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]


class SmokeFailure(RuntimeError):
    """A deployment boundary probe did not meet the contract."""


def origin(value: str) -> str:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise argparse.ArgumentTypeError("expected a valid origin URL") from None

    loopback = parts.hostname in {"127.0.0.1", "::1", "localhost"}
    if (
        not parts.hostname
        or parts.username is not None
        or port == 0
        or any(char.isspace() for char in value)
        or value != f"{parts.scheme}://{parts.netloc}"
        or not (parts.scheme == "https" or (parts.scheme == "http" and loopback))
    ):
        raise argparse.ArgumentTypeError("use an exact HTTPS origin or a local HTTP origin")
    return value


def expect(response: httpx.Response, status: int, label: str) -> None:
    if response.status_code != status:
        raise SmokeFailure(f"{label}: expected HTTP {status}, got {response.status_code}")


def check_cors(client: httpx.Client, frontend: str, path: str) -> None:
    preflight = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,last-event-id",
    }
    allowed = client.options(path, headers={**preflight, "Origin": frontend})
    expect(allowed, 200, "frontend CORS preflight")
    if allowed.headers.get("access-control-allow-origin") != frontend:
        raise SmokeFailure("CORS did not echo the exact frontend origin")

    untrusted = client.options(path, headers={**preflight, "Origin": "https://not-proofgate.invalid"})
    expect(untrusted, 400, "untrusted CORS preflight")
    if "access-control-allow-origin" in untrusted.headers:
        raise SmokeFailure("CORS allowed an untrusted origin")


def session(client: httpx.Client) -> tuple[str, str]:
    response = client.post("/api/v1/sessions", json={"domain": "fintech"})
    expect(response, 201, "synthetic session creation")
    try:
        payload = response.json()
        session_id = str(UUID(payload["session_id"]))
        token = payload["session_token"]
        if not isinstance(token, str) or len(token) < 32:
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SmokeFailure("invalid session credential envelope") from None
    if response.headers.get("cache-control") != "no-store":
        raise SmokeFailure("session credential response lacks Cache-Control: no-store")
    return session_id, token


def check_boundary(client: httpx.Client, frontend: str) -> None:
    expect(client.get("/health"), 200, "backend liveness")
    first_id, first_token = session(client)
    second_id, second_token = session(client)
    if first_id == second_id or first_token == second_token:
        raise SmokeFailure("session credentials were reused")
    first_path = f"/api/v1/sessions/{first_id}"
    expect(client.get(first_path), 401, "missing bearer")
    expect(
        client.get(first_path, headers={"Authorization": f"Bearer {second_token}"}),
        401, "cross-session bearer",
    )
    owned = client.get(first_path, headers={"Authorization": f"Bearer {first_token}", "Origin": frontend})
    expect(owned, 200, "owner bearer")
    if first_token in owned.text or owned.headers.get("cache-control") != "no-store":
        raise SmokeFailure("session lookup echoed a token or permits caching")
    if owned.headers.get("access-control-allow-origin") != frontend:
        raise SmokeFailure("authenticated browser response lacks the exact allowed origin")

    check_cors(client, frontend, first_path + "/runs/" + str(uuid4()) + "/events")
    oversized = client.post(
        "/api/v1/sessions", content=b" " * 16_384 + b'{"domain":"fintech"}',
        headers={"Content-Type": "application/json"},
    )
    expect(oversized, 422, "POST body size cap")

    private_path = f"/internal/v1/sessions/{first_id}/runs/{uuid4()}/tools/get_order"
    expect(
        client.post(private_path, json={}, headers={"Authorization": f"Bearer {first_token}"}),
        404, "private route unmounted on public listener",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True, type=origin, help="exact backend origin")
    parser.add_argument("--frontend", required=True, type=origin, help="exact Mission Control origin")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            page = client.get(args.frontend)
            expect(page, 200, "Mission Control frontend")
            if "ProofGate" not in page.text:
                raise SmokeFailure("frontend HTML did not identify ProofGate")
        with httpx.Client(
            base_url=args.api, timeout=15, follow_redirects=False, trust_env=False,
        ) as client:
            check_boundary(client, args.frontend)
    except SmokeFailure as exc:
        print(f"Smoke boundary failed: {exc}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"Smoke transport failed: {type(exc).__name__}", file=sys.stderr)
        return 1

    print("Public boundary probes passed. Running FIN-001 regression.", file=sys.stderr)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend")}
    try:
        result = subprocess.run(
            [sys.executable, "-m", "proofgate.regression", "--base-url", args.api],
            cwd=ROOT, env=env, timeout=120, check=False,
        )
    except subprocess.TimeoutExpired:
        print("FIN-001 CLI exceeded the smoke timeout", file=sys.stderr)
        return 2
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
