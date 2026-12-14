# SPDX-License-Identifier: 0BSD

import contextlib
import hashlib
import hmac
import os
import re
import secrets
import signal
import sys
import threading
import time

# Prevents a second meshchat main() if Java starts two threads (e.g. activity edge cases).
_server_loop_lock = threading.Lock()
_server_loop_active = False
_ANDROID_API_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def _ensure_android_reticulum_config(reticulum_config_dir):
    if not reticulum_config_dir:
        return

    config_path = os.path.join(reticulum_config_dir, "config")
    if os.path.exists(config_path):
        from meshchatnext.src.backend.reticulum_config_guard import (
            repair_unparseable_reticulum_config,
        )

        # Preserve a damaged file before Android rewrites flags or decodes it.
        if repair_unparseable_reticulum_config(config_path):
            return
        with open(config_path, encoding="utf-8") as existing_file:
            content = existing_file.read()
        changed = False
        if "share_instance = Yes" in content:
            content = content.replace("share_instance = Yes", "share_instance = No")
            changed = True
        if "panic_on_interface_error" not in content:
            if "[reticulum]" in content:
                content = content.replace(
                    "[reticulum]",
                    "[reticulum]\n  panic_on_interface_error = No",
                    1,
                )
            else:
                content = "[reticulum]\n  panic_on_interface_error = No\n\n" + content
            changed = True
        if changed:
            with open(config_path, "w", encoding="utf-8") as config_file:
                config_file.write(content)
        return

    with open(config_path, "w", encoding="utf-8") as config_file:
        config_file.write(
            "[reticulum]\n"
            "  share_instance = No\n"
            "  panic_on_interface_error = No\n"
            "\n"
            "[interfaces]\n",
        )


def _patch_asyncio_signal_handlers_for_android():
    try:
        from asyncio import unix_events
    except Exception:
        return None

    loop_cls = getattr(unix_events, "_UnixSelectorEventLoop", None)
    if loop_cls is None:
        return None

    original_add_signal_handler = loop_cls.add_signal_handler

    def _safe_add_signal_handler(self, sig, callback, *args):
        try:
            return original_add_signal_handler(self, sig, callback, *args)
        except (RuntimeError, ValueError) as exc:
            message = str(exc)
            if "set_wakeup_fd only works in main thread" in message:
                return None
            if "main thread of the main interpreter" in message:
                return None
            raise

    loop_cls.add_signal_handler = _safe_add_signal_handler
    return loop_cls, original_add_signal_handler


def _patch_aiohttp_run_app_for_android():
    try:
        from aiohttp import web
    except Exception:
        return None

    original_run_app = web.run_app

    def _safe_run_app(*args, **kwargs):
        kwargs.setdefault("handle_signals", False)
        return original_run_app(*args, **kwargs)

    web.run_app = _safe_run_app
    return web, original_run_app


def _clear_stale_storage_lock(storage_dir):
    """Drop a leftover soft lock from a previous process death.

    Android often lacks flock (ENOSYS), so StorageLock falls back to a PID
    file. After force-stop / crash the old PID may still look "alive" under
    Android's process model, which would make boot exit with SystemExit(1).
    The Java wrapper already serializes start_server, so clearing is safe.
    """
    if not storage_dir:
        return
    lock_path = os.path.join(storage_dir, ".meshchatnext.lock")
    try:
        if os.path.exists(lock_path):
            os.remove(lock_path)
    except OSError as exc:
        print(f"meshchat_wrapper: could not clear storage lock: {exc}")


def _patch_rns_panic_for_android():
    """Stop RNS.panic/os._exit from killing the whole Android process."""
    try:
        from meshchatnext.src.backend.rns_startup_recovery import (
            install_rns_panic_containment,
        )

        return install_rns_panic_containment()
    except Exception as exc:
        print(f"meshchat_wrapper: RNS panic containment skipped: {exc}")
        return False


def _install_android_rnode_support(activity=None):
    try:
        from meshchatnext.src.backend.android_rnode import install_android_rnode_support

        ok = install_android_rnode_support(activity)
        if ok:
            print("meshchat_wrapper: Android RNode USB/Bluetooth support ready")
        else:
            print("meshchat_wrapper: Android RNode support not fully configured")
    except Exception as exc:
        print(f"meshchat_wrapper: Android RNode support skipped: {exc}")


def _install_android_locallink_support(activity=None):
    try:
        from meshchatnext.src.backend.android_locallink import install_android_locallink

        ok = install_android_locallink(activity)
        if ok:
            print("meshchat_wrapper: Android local-link support ready")
        else:
            print("meshchat_wrapper: Android local-link support not fully configured")
    except Exception as exc:
        print(f"meshchat_wrapper: Android local-link support skipped: {exc}")


def _probe_local_status_payload(port, timeout=1.5):
    import http.client
    import json
    import ssl

    def _fetch(use_https):
        conn = None
        try:
            if use_https:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                conn = http.client.HTTPSConnection(
                    "127.0.0.1",
                    port,
                    timeout=timeout,
                    context=context,
                )
            else:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
            conn.request("GET", "/api/v1/status")
            response = conn.getresponse()
            body = response.read()
            if response.status != 200:
                return None
            return json.loads(body.decode("utf-8"))
        except Exception:
            return None
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()

    return _fetch(True) or _fetch(False)


def _probe_android_backend(port, api_token, timeout=1.5):
    import http.client
    import json
    import ssl

    nonce = secrets.token_urlsafe(32)
    expected = hmac.new(
        api_token.encode("ascii"),
        nonce.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()

    def _fetch(use_https):
        conn = None
        try:
            if use_https:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                conn = http.client.HTTPSConnection(
                    "127.0.0.1",
                    port,
                    timeout=timeout,
                    context=context,
                )
            else:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
            conn.request(
                "GET",
                f"/.well-known/meshchat-android-auth?nonce={nonce}",
            )
            response = conn.getresponse()
            body = response.read()
            if response.status != 200:
                return False
            proof = json.loads(body.decode("utf-8")).get("proof")
            return isinstance(proof, str) and hmac.compare_digest(proof, expected)
        except Exception:
            return False
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()

    return _fetch(True) or _fetch(False)


def _local_backend_matches(port, timeout=1.5, api_token=None):
    if api_token:
        return _probe_android_backend(port, api_token, timeout=timeout)
    payload = _probe_local_status_payload(port, timeout=timeout)
    if not isinstance(payload, dict):
        return False
    expected_keys = {"stage", "network_ready", "listen_port", "https_enabled"}
    if not expected_keys.issubset(payload.keys()):
        return False
    return payload.get("listen_port") == port


def _wait_for_own_backend_or_free_port(
    port,
    *,
    api_token=None,
    wait_seconds=3.0,
    poll_interval=0.3,
    probe_timeout=1.5,
):
    from meshchatnext.src.backend.interface_port_check import is_port_in_use

    deadline = time.monotonic() + wait_seconds
    while True:
        if not is_port_in_use("127.0.0.1", port):
            return "free"
        if _local_backend_matches(
            port,
            timeout=probe_timeout,
            api_token=api_token,
        ):
            return "serving"
        if time.monotonic() >= deadline:
            return "busy"
        time.sleep(poll_interval)


def start_server(
    port=8000,
    app_files_dir=None,
    activity=None,
    background=False,
    api_token=None,
):
    global _server_loop_active
    if not isinstance(api_token, str) or not _ANDROID_API_TOKEN_RE.fullmatch(api_token):
        raise RuntimeError("Android local backend authorization is unavailable")
    with _server_loop_lock:
        # Activity recreation must refresh UI-capable bridges even when the
        # backend is running. A service joining that backend must leave those
        # bridges alone: replacing the Activity would also reset Wi-Fi Aware.
        # Serialize both binding and claiming the loop so a cold service start
        # cannot overwrite a newer Activity's context.
        if not background or not _server_loop_active:
            _install_android_rnode_support(activity)
            _install_android_locallink_support(activity)
        if _server_loop_active:
            print("meshchat_wrapper: start_server ignored (server loop already active)")
            return
        _server_loop_active = True
    try:
        storage_dir = None
        reticulum_config_dir = None
        if app_files_dir:
            base_dir = os.path.join(app_files_dir, "meshchatnext")
            storage_dir = os.path.join(base_dir, "storage")
            reticulum_config_dir = os.path.join(base_dir, "reticulum")
            os.makedirs(storage_dir, exist_ok=True)
            os.makedirs(reticulum_config_dir, exist_ok=True)
            _ensure_android_reticulum_config(reticulum_config_dir)
            _clear_stale_storage_lock(storage_dir)

        try:
            port_outcome = _wait_for_own_backend_or_free_port(
                port,
                api_token=api_token,
            )
        except Exception as port_check_exc:
            port_outcome = "free"
            print(
                f"meshchat_wrapper: port availability check skipped: {port_check_exc}",
            )

        if port_outcome == "serving":
            print(
                f"meshchat_wrapper: Meshchat neXt backend already serving on port {port}, "
                "skipping duplicate start_server (activity was likely recreated)",
            )
            return
        if port_outcome == "busy":
            print(
                f"meshchat_wrapper: port {port} is still occupied by another process "
                "after waiting, attempting to start anyway",
            )

        original_signal = signal.signal

        def _safe_signal(sig, handler):
            try:
                return original_signal(sig, handler)
            except ValueError as exc:
                if "main thread of the main interpreter" in str(exc):
                    return None
                raise

        signal.signal = _safe_signal
        asyncio_signal_patch = _patch_asyncio_signal_handlers_for_android()
        aiohttp_run_app_patch = _patch_aiohttp_run_app_for_android()
        _patch_rns_panic_for_android()
        # Codec2 must be ready before any import that pulls LXST.Codecs (soft-import
        # locks Codec2=None for the process if pycodec2 fails on first import).
        try:
            from meshchatnext.android_codec2 import (
                ensure_codec2_native_library,
                ensure_lxst_codec2_binding,
                probe_pycodec2,
            )

            ensure_codec2_native_library(force=True)
            ok, err = probe_pycodec2()
            if ok:
                bound = ensure_lxst_codec2_binding()
                print(
                    "meshchat_wrapper: Codec2/pycodec2 ready"
                    + (" (LXST bound)" if bound else " (LXST bind deferred)"),
                )
            else:
                print(f"meshchat_wrapper: Codec2/pycodec2 unavailable: {err}")
        except Exception as codec2_exc:
            print(f"meshchat_wrapper: Codec2 preload skipped: {codec2_exc}")
        from meshchatnext.meshchat import ReticulumMeshChat, main

        try:
            from meshchatnext.android_codec2 import ensure_lxst_codec2_binding

            if ensure_lxst_codec2_binding():
                print(
                    "meshchat_wrapper: LXST Codec2 binding confirmed after meshchat import",
                )
        except Exception as bind_exc:
            print(f"meshchat_wrapper: LXST Codec2 bind skipped: {bind_exc}")

        try:
            from meshchatnext.android_push_bridge import install_websocket_hook

            install_websocket_hook(ReticulumMeshChat)
        except Exception as hook_exc:
            print(f"meshchat_wrapper: install_websocket_hook skipped: {hook_exc}")

        sys.argv = [
            "meshchat",
            "--headless",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            # A valid URL-safe value may begin with a dash. Keep it attached
            # so argparse never interprets it as a separate option.
            f"--android-api-token={api_token}",
        ]
        if storage_dir:
            sys.argv.extend(["--storage-dir", storage_dir])
        if reticulum_config_dir:
            sys.argv.extend(["--reticulum-config-dir", reticulum_config_dir])

        try:
            main()
        finally:
            signal.signal = original_signal
            if asyncio_signal_patch is not None:
                loop_cls, original_add_signal_handler = asyncio_signal_patch
                loop_cls.add_signal_handler = original_add_signal_handler
            if aiohttp_run_app_patch is not None:
                web_module, original_run_app = aiohttp_run_app_patch
                web_module.run_app = original_run_app
    except SystemExit as e:
        # Chaquopy surfaces SystemExit as PyException; re-raise as RuntimeError
        # so Java retry/error UI gets a readable message.
        code = getattr(e, "code", e)
        cause = e.__cause__ or e.__context__
        cause_text = str(cause).strip() if cause is not None else ""
        if cause_text:
            message = f"Meshchat neXt exited during startup (code={code}): {cause_text}"
        else:
            message = f"Meshchat neXt exited during startup (code={code})"
        print(f"Error starting Meshchat neXt server: {message}")
        raise RuntimeError(message) from e
    except Exception as e:
        print(f"Error starting Meshchat neXt server: {e}")
        import traceback

        traceback.print_exc()
        raise
    finally:
        with _server_loop_lock:
            _server_loop_active = False
