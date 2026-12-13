# SPDX-License-Identifier: 0BSD
"""Read-only checks for the debug backend on a disposable Android emulator."""

import argparse
import hashlib
import hmac
import http.client
import json
import re
import secrets
import shutil
import ssl
import subprocess
from contextlib import closing


def emulator_api(adb, serial, package, port, *, timeout=5, certificate=None):
    """Keep app-private material in memory, out of argv, logs and reports."""
    if (
        not re.fullmatch(r"emulator-[0-9]+", serial)
        or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", package
        )
        or not 1024 <= port <= 65535
        or adb("shell", "getprop", "ro.kernel.qemu").strip() != b"1"
    ):
        raise RuntimeError("Only an explicitly selected emulator is permitted")
    # run-as also enforces that the selected package is debuggable.
    token = adb(
        "exec-out", "run-as", package, "cat", "no_backup/local_backend_api_token"
    ).strip()
    if not re.fullmatch(rb"[A-Za-z0-9_-]{43}", token):
        raise ValueError("Debug backend not ready")
    # The public certificate alone is not evidence of app ownership.
    pem = certificate or ssl.get_server_certificate(
        ("127.0.0.1", port), timeout=timeout
    )
    context = ssl.create_default_context(cadata=pem)

    def get(path):
        if path not in ("status", "auth/csrf", "config"):
            raise ValueError("Unexpected fixture endpoint")
        with closing(
            http.client.HTTPSConnection(
                "127.0.0.1", port, context=context, timeout=timeout
            )
        ) as conn:
            conn.connect()
            # Never reconnect between the proof and the authenticated GET.
            conn.auto_open = False
            pin = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
            nonce = secrets.token_urlsafe(32)
            conn.request("GET", "/.well-known/meshchat-android-auth?nonce=" + nonce)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("Ownership probe unavailable")
            proof = json.loads(response.read(4096)).get("tls_proof")
            expected = hmac.digest(
                token, f"{nonce}:{pin}".encode("ascii"), "sha256"
            ).hex()
            if not isinstance(proof, str) or not hmac.compare_digest(proof, expected):
                raise RuntimeError("Backend TLS ownership proof rejected")
            if path == "status":
                conn.request("GET", "/api/v1/status")
                response = conn.getresponse()
                response.read(4096)
                if response.status != 401:
                    raise RuntimeError("Anonymous status must be rejected")
            conn.request(
                "GET", "/api/v1/" + path, headers={"X-Meshchat-Android-Token": token}
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"Backend returned HTTP {response.status}")
            return json.loads(response.read())

    return get


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--timeout", type=float, default=5)
    args = parser.parse_args()
    executable = shutil.which("adb")
    if executable is None:
        parser.error("adb not found")

    def adb(*command):
        return subprocess.check_output(
            [executable, "-s", args.serial, *command],
            timeout=10,
            stderr=subprocess.DEVNULL,
        )

    try:
        api = emulator_api(
            adb, args.serial, args.package, args.port, timeout=args.timeout
        )
        state = api("status").get("status")
        if state in ("ok", "starting"):
            print(state)
            return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as error:
        print("Probe unavailable:", type(error).__name__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
