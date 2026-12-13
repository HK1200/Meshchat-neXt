#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Start an unchanged staged desktop backend with an isolated, offline profile."""

import argparse
import hashlib
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPOSITORY = "HK1200/Meshchat-neXt"
TARGETS = {
    "windows": ("windows", "win-portable.exe"),
    "mac-arm64": ("macos", "mac-arm64.dmg"),
    "mac-x64": ("macos-x64", "mac-x64.dmg"),
}


def validate(run, listing, tag, source, target, tag_source):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or not re.fullmatch(
        r"[0-9a-f]{40}", source
    ):
        raise ValueError(
            "Expected an immutable stable application tag and full source hash"
        )
    if target not in TARGETS or tag_source != source:
        raise ValueError("Candidate tag/source or platform mismatch")
    if (
        run.get("head_sha") != source
        or run.get("head_branch") != tag
        or run.get("event") not in ("push", "workflow_dispatch")
        or run.get("path") != ".github/workflows/build-release.yml"
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise ValueError("Expected the completed, successful tagged application build")
    artifacts = listing.get("artifacts", [])
    if listing.get("total_count") != len(artifacts):
        raise ValueError("Incomplete artifact inventory")
    name = f"meshchatnext-{TARGETS[target][0]}-{tag}-{run['id']}"
    selected = [a for a in artifacts if a.get("name") == name]
    if len(selected) != 1:
        raise ValueError("Expected one original platform artifact")
    artifact = selected[0]
    if (
        artifact.get("expired")
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact.get("digest") or "")
        or artifact.get("workflow_run", {}).get("head_sha") != source
        or artifact.get("workflow_run", {}).get("id") != run["id"]
    ):
        raise ValueError("Artifact source, expiry, original digest or run mismatch")
    return artifact


def extract_original(archive, destination, expected_digest):
    digest = hashlib.file_digest(archive.open("rb"), "sha256").hexdigest()
    if "sha256:" + digest != expected_digest:
        raise ValueError("Original GitHub artifact archive digest mismatch")
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) > 10000 or sum(e.file_size for e in entries) > 4 * 1024**3:
            raise ValueError("Unexpected artifact expansion")
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if (
                not path.parts
                or path.is_absolute()
                or any(p in ("..", "") for p in path.parts)
                or "\\" in entry.filename
                or ":" in entry.filename
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise ValueError("Unsafe artifact member")
        z.extractall(destination)
    return digest


def program(name):
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"Required runner tool is unavailable: {name}")
    return path


def gh_json(path):
    return json.loads(
        subprocess.check_output([program("gh"), "api", path], text=True, timeout=60)
    )


def stop_owned(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            [program("taskkill"), "/PID", str(process.pid), "/T", "/F"],
            check=True,
            capture_output=True,
            timeout=20,
        )
    else:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=20)


def smoke(executable, output, version):
    proof = _profile_smoke(executable, output, version, protected=False)
    proof["password_auth"] = _profile_smoke(executable, output, version, protected=True)
    return proof


def verify_sign_in(request, password, *, first_start):
    state = request("/api/v1/auth/status")
    if (
        state.get("auth_enabled") is not True
        or state.get("authenticated") is not False
        or state.get("password_set") is not (not first_start)
    ):
        raise ValueError("Unexpected packaged authentication state under --auth")
    try:
        request("/api/v1/config")
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
        error.close()
    else:
        raise ValueError("Anonymous configuration request succeeded under --auth")
    action = "setup" if first_start else "login"
    request(f"/api/v1/auth/{action}", {"password": password}, method="POST")
    if request("/api/v1/auth/status").get("authenticated") is not True:
        raise ValueError("Packaged sign-in failed")


def _profile_smoke(executable, output, version, *, protected):
    profile = output / ("protected-profile" if protected else "isolated-profile")
    rns = profile / ".reticulum"
    rns.mkdir(parents=True)
    (rns / "config").write_text(
        "[reticulum]\nenable_transport = no\nshare_instance = no\n[logging]\nloglevel = 4\n[interfaces]\n"
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            raise ValueError("The isolated backend must not redirect requests")

    cookies = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(
        NoRedirect(),
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(cookies),
    )

    def request(path, data=None, *, method="PATCH"):
        body = json.dumps(data).encode() if data is not None else None
        headers = {"Origin": base, "Content-Type": "application/json"}
        if data is not None:
            headers["X-CSRF-Token"] = request("/api/v1/auth/csrf")["csrf_token"]
        # The base is a literal loopback HTTP endpoint; redirects are rejected.
        req = urllib.request.Request(  # noqa: S310
            base + path,
            body,
            headers,
            method=method if data is not None else "GET",
        )
        with client.open(req, timeout=5) as response:
            value = response.read(4 * 1024 * 1024)
            return json.loads(value) if path.startswith("/api/") else value

    command = [
        str(executable),
        "--headless",
        "--no-https",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--data-dir",
        str(profile),
    ]
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MESHCHAT_")
    }
    password = secrets.token_urlsafe(32)
    if protected:
        command.append("--auth")
    prefix = "protected" if protected else "backend"
    initial = None
    rounds = []
    for attempt in range(2):
        cookies.clear()
        with (output / f"{prefix}-start-{attempt}.log").open("wb") as log:
            process = subprocess.Popen(
                command,
                cwd=executable.parent,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                env=environment,
            )
            try:
                deadline = time.monotonic() + 90
                status = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"Packaged backend exited at startup ({process.returncode}); see retained log"
                        )
                    try:
                        status = request("/api/v1/status")
                        if status.get("network_ready") and status.get("ui_ready"):
                            break
                        if status.get("stage") == "failed":
                            raise RuntimeError(
                                "Packaged backend reported failed startup"
                            )
                    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                        pass
                    time.sleep(0.5)
                else:
                    raise TimeoutError(
                        "Packaged backend did not reach network/UI readiness"
                    )
                if status["version"] != version or not status.get("is_loopback_bind"):
                    raise ValueError("Wrong packaged version or listening address")
                if protected:
                    verify_sign_in(request, password, first_start=attempt == 0)
                if request("/api/v1/reticulum/interfaces")["interfaces"]:
                    raise ValueError(
                        "Offline qualification unexpectedly configured a network interface"
                    )
                index = request("/")
                if b'id="app"' not in index and b"id='app'" not in index:
                    raise ValueError(
                        "Packaged frontend document is missing its application root"
                    )
                config = request("/api/v1/config")["config"]
                identity = hashlib.file_digest(
                    (profile / "storage/identity").open("rb"), "sha256"
                ).hexdigest()
                current = {
                    key: config[key]
                    for key in (
                        "identity_hash",
                        "identity_public_key",
                        "lxmf_address_hash",
                    )
                }
                current["private_identity_sha256"] = identity
                if attempt == 0:
                    initial = current
                    updated = request(
                        "/api/v1/config",
                        {
                            "display_name": "Offline candidate profile",
                            "auto_announce_enabled": False,
                        },
                    )["config"]
                    if (
                        updated["display_name"] != "Offline candidate profile"
                        or updated["auto_announce_enabled"]
                    ):
                        raise ValueError("Isolated test settings were not saved")
                elif (
                    current != initial
                    or config["display_name"] != "Offline candidate profile"
                    or config["auto_announce_enabled"]
                ):
                    raise ValueError(
                        "Identity or saved settings changed after a process restart"
                    )
                rounds.append(
                    {
                        "startup_ready": True,
                        "anonymous_configuration_denied_and_sign_in_verified": protected,
                        "frontend_served": True,
                        "version": version,
                        "loopback_only": True,
                        "identity_preserved": current == initial,
                        "settings_preserved": True,
                    }
                )
            finally:
                stop_owned(process)
    return {
        "passed": True,
        "rounds": rounds,
        "private_identity_and_settings_survived_restart": True,
        "public_interfaces_configured": False,
        "physical_devices_touched": False,
        "GUI_or_acoustic_test": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.run <= 0 or os.environ.get("GITHUB_REPOSITORY") != REPOSITORY:
        raise ValueError("Only owner-repository candidate qualification is supported")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    proof = {
        "ok": False,
        "source": args.source,
        "tag": args.tag,
        "run": args.run,
        "target": args.target,
        "releases_written": False,
        "source_tag_changed": False,
    }
    mounted = None
    try:
        api = f"repos/{REPOSITORY}"
        run = gh_json(f"{api}/actions/runs/{args.run}")
        listing = gh_json(f"{api}/actions/runs/{args.run}/artifacts?per_page=100")
        tag = gh_json(f"{api}/commits/{args.tag}")
        if run.get("id") != args.run:
            raise ValueError("Build run identifier mismatch")
        artifact = validate(
            run, listing, args.tag, args.source, args.target, tag["sha"]
        )
        proof["artifact"] = artifact
        archive = output / "original-artifact.zip"
        with archive.open("wb") as stream:
            subprocess.run(
                [program("gh"), "api", f"{api}/actions/artifacts/{artifact['id']}/zip"],
                stdout=stream,
                check=True,
                timeout=180,
            )
        proof["original_artifact_digest_verified"] = extract_original(
            archive, output / "assets", artifact["digest"]
        )
        asset = output / "assets" / f"MeshchatNext-{args.tag}-{TARGETS[args.target][1]}"
        proof["asset_sha256"] = hashlib.file_digest(
            asset.open("rb"), "sha256"
        ).hexdigest()
        if args.target == "windows":
            seven = shutil.which("7z") or str(
                Path(os.environ["ProgramFiles"]) / "7-Zip/7z.exe"
            )
            container = output / "portable"
            subprocess.run(
                [seven, "x", str(asset), "-o" + str(container), "-y"],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=90,
            )
            (payload,) = container.rglob("app-64.7z")
            bundle = output / "unpacked"
            subprocess.run(
                [seven, "x", str(payload), "-o" + str(bundle), "-y"],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=90,
            )
            (executable,) = (
                p
                for p in bundle.rglob("MeshchatNext.exe")
                if (p.parent / "lib").is_dir()
            )
        else:
            mounted = output / "mounted"
            mounted.mkdir()
            subprocess.run(
                [
                    "/usr/bin/hdiutil",
                    "attach",
                    str(asset),
                    "-nobrowse",
                    "-readonly",
                    "-mountpoint",
                    str(mounted),
                ],
                check=True,
                timeout=90,
            )
            (executable,) = (
                p
                for p in mounted.rglob("MeshchatNext")
                if p.is_file() and (p.parent / "lib").is_dir()
            )
        proof["backend_executable_sha256"] = hashlib.file_digest(
            executable.open("rb"), "sha256"
        ).hexdigest()
        with (output / "frozen-import-probe.log").open("wb") as log:
            subprocess.run(
                [
                    str(executable),
                    "--meshchatnext-run-module",
                    "meshchatnext.src.backend.frozen_freeze_probe",
                ],
                cwd=executable.parent,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=90,
            )
        proof["frozen_native_import_probe_passed"] = True
        proof["runtime"] = smoke(executable, output, args.tag[1:])
        proof["ok"] = True
    except Exception as error:
        proof["error"] = str(error)
        raise
    finally:
        if mounted is not None:
            detached = subprocess.run(
                ["/usr/bin/hdiutil", "detach", str(mounted)],
                capture_output=True,
                timeout=60,
            )
            proof["owned_image_detached"] = detached.returncode == 0
            if detached.returncode:
                proof["ok"] = False
        (output / "proof.json").write_text(json.dumps(proof, indent=2) + "\n")
        print(
            json.dumps(
                {
                    key: proof.get(key)
                    for key in ("ok", "source", "tag", "run", "target", "error")
                }
            )
        )
    if not proof["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
