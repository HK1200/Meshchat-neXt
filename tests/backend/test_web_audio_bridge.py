# SPDX-License-Identifier: 0BSD

import asyncio
import json
import types
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from meshchatnext.src.backend.web_audio_bridge import (
    WebAudioBridge,
    WebAudioSink,
    WebAudioSource,
)


class _DummySink:
    def __init__(self):
        self.frames = []

    def can_receive(self, from_source=None):
        return True

    def handle_frame(self, frame, source):
        self.frames.append(frame)


@pytest.mark.parametrize(
    ("frame_ms", "wire_frames", "expected"), [(20, 1, 3), (60, 2, 2), (200, 4, 1)]
)
def test_web_audio_source_reframes_pcm_for_current_profile(
    frame_ms, wire_frames, expected
):
    sink = _DummySink()
    src = WebAudioSource(target_frame_ms=frame_ms, sink=sink)
    pcm = np.arange(2880 * wire_frames, dtype="<i2").tobytes()
    for offset in range(0, len(pcm), 5760):
        src.push_pcm(pcm[offset : offset + 5760])
    assert len(sink.frames) == expected
    assert all(
        src.codec.decode(frame).shape == (frame_ms * 48, 1) for frame in sink.frames
    )

    src.stop()
    src.push_pcm(b"\0" * (frame_ms * 96 - 2))
    assert len(sink.frames) == expected


def test_web_audio_source_empty_pcm_does_not_push():
    sink = _DummySink()
    src = WebAudioSource(target_frame_ms=60, sink=sink)
    src.push_pcm(b"")
    assert len(sink.frames) == 0


def test_web_audio_source_drops_oversized_pcm_frame():
    sink = _DummySink()
    src = WebAudioSource(target_frame_ms=60, sink=sink)
    src.push_pcm(b"\x00" * (WebAudioSource.MAX_PCM_BYTES + 1))
    assert len(sink.frames) == 0


def test_web_audio_source_respects_sink_can_receive_false():
    sink = MagicMock()
    sink.can_receive.return_value = False
    src = WebAudioSource(target_frame_ms=60, sink=sink)
    src.push_pcm(np.zeros(2880, dtype=np.int16).tobytes())
    sink.handle_frame.assert_not_called()


def test_web_audio_source_can_receive_and_handle_frame_are_safe():
    sink = _DummySink()
    src = WebAudioSource(target_frame_ms=0, sink=sink)
    assert src.can_receive() is True
    src.handle_frame(None, None)


def test_web_audio_sink_encodes_and_sends_bytes():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    sent = []

    async def _send_bytes(data):
        sent.append(data)

    sink = WebAudioSink(loop, _send_bytes)
    sink.handle_frame(np.zeros((160, 1), dtype=np.float32), None)
    loop.run_until_complete(asyncio.sleep(0.01))
    loop.close()
    assert sent, "expected audio bytes to be queued for sending"


@pytest.mark.asyncio
async def test_web_audio_sink_forwards_non_numpy_frame_unchanged():
    sent = []

    async def _send_bytes(data):
        sent.append(data)

    sink = WebAudioSink(asyncio.get_running_loop(), _send_bytes)
    sink.handle_frame(b"\xff\x00", MagicMock())
    await asyncio.sleep(0.02)
    assert sent == [b"\xff\x00"]


@pytest.mark.asyncio
async def test_web_audio_sink_numpy_frame_clips_to_int16_range():
    sent = []

    async def _send_bytes(data):
        sent.append(data)

    sink = WebAudioSink(asyncio.get_running_loop(), _send_bytes)
    arr = np.array([[2.0], [-2.0]], dtype=np.float32)
    sink.handle_frame(arr, None)
    await asyncio.sleep(0.02)
    assert len(sent) == 1
    out = np.frombuffer(sent[0], dtype=np.int16)
    assert out[0] == 32767
    assert out[1] == -32767


@pytest.mark.asyncio
@pytest.mark.parametrize("rate", [24000, 48000])
async def test_web_audio_sink_preserves_pitch_and_duration_for_stereo(rate):
    sent = []
    ready = asyncio.Event()

    async def _send_bytes(data):
        sent.append(data)
        ready.set()

    sink = WebAudioSink(asyncio.get_running_loop(), _send_bytes)
    tone = np.sin(2 * np.pi * 450 * np.arange(rate // 10) / rate).astype(np.float32)
    stereo = np.column_stack((tone * 0.8, tone * 0.4))
    source = MagicMock(samplerate=rate)
    sink.handle_frame(stereo, source)
    await asyncio.wait_for(ready.wait(), timeout=1)
    pcm = np.frombuffer(sent[0], dtype="<i2")
    assert len(pcm) == 4800
    assert np.argmax(np.abs(np.fft.rfft(pcm))) * 10 == 450
    assert max(pcm) == pytest.approx(0.6 * 32767, rel=0.01)


@pytest.mark.asyncio
async def test_web_audio_bridge_lazy_loop():
    """Test that WebAudioBridge retrieves the loop lazily to avoid startup crashes."""
    mock_tele_mgr = MagicMock()
    mock_config_mgr = MagicMock()

    # Mock get_event_loop to simulate it not being available during init
    with patch("asyncio.get_event_loop", side_effect=RuntimeError("No running loop")):
        bridge = WebAudioBridge(mock_tele_mgr, mock_config_mgr)
        assert bridge._loop is None

        # Simulate a running loop
        current_loop = asyncio.get_running_loop()
        assert bridge.loop == current_loop
        assert bridge._loop == current_loop


def test_web_audio_config_enabled_follows_telephone_web_audio_flag():
    cfg = MagicMock()
    cfg.telephone_web_audio_enabled.get.return_value = True
    bridge = WebAudioBridge(None, cfg)
    assert bridge.config_enabled() is True
    cfg.telephone_web_audio_enabled.get.return_value = False
    assert bridge.config_enabled() is False


def test_web_audio_config_disabled_without_config_manager():
    bridge = WebAudioBridge(None, None)
    assert not bridge.config_enabled()


def test_web_audio_config_enabled_false_without_flag_attribute():
    class _Cfg:
        pass

    bridge = WebAudioBridge(None, _Cfg())
    assert bridge.config_enabled() is False


def test_web_audio_allow_fallback_follows_config():
    cfg = MagicMock()
    cfg.telephone_web_audio_allow_fallback.get.return_value = True
    bridge = WebAudioBridge(None, cfg)
    assert bridge.allow_fallback() is True
    cfg.telephone_web_audio_allow_fallback.get.return_value = False
    assert bridge.allow_fallback() is False


def test_web_audio_allow_fallback_false_without_flag_attribute():
    class _Cfg:
        pass

    bridge = WebAudioBridge(None, _Cfg())
    assert bridge.allow_fallback() is False


def test_web_audio_bridge_asyncutils_fallback():
    """Test that WebAudioBridge falls back to AsyncUtils.main_loop if no loop is running."""
    from meshchatnext.src.backend.async_utils import AsyncUtils

    AsyncUtils.main_loop = None
    AsyncUtils._pending_coroutines.clear()

    mock_loop = MagicMock(spec=asyncio.AbstractEventLoop)
    mock_loop.is_running.return_value = False
    AsyncUtils.set_main_loop(mock_loop)

    mock_tele_mgr = MagicMock()
    mock_config_mgr = MagicMock()

    with patch("asyncio.get_running_loop", side_effect=RuntimeError):
        bridge = WebAudioBridge(mock_tele_mgr, mock_config_mgr)
        assert bridge.loop == mock_loop
        assert bridge._loop == mock_loop


def test_attach_client_returns_false_without_active_call():
    tele_mgr = MagicMock()
    tele_mgr.telephone = MagicMock()
    tele_mgr.telephone.active_call = None
    bridge = WebAudioBridge(tele_mgr, MagicMock())

    mock_client = MagicMock()
    attached = bridge.attach_client(mock_client)

    assert attached is False
    assert mock_client not in bridge.clients


def test_attach_client_enforces_atomic_client_cap():
    tele_mgr = MagicMock()
    tele_mgr.telephone.active_call = object()
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge.clients.update(object() for _ in range(bridge.MAX_CLIENTS))
    bridge._ensure_remote_tx = MagicMock()
    bridge._ensure_rx_tee = MagicMock()

    assert bridge.attach_client(object()) is False
    assert len(bridge.clients) == bridge.MAX_CLIENTS
    bridge._ensure_remote_tx.assert_not_called()
    bridge._ensure_rx_tee.assert_not_called()


class _TeleMgrNoTelephone:
    """Telephone manager shape without a telephone attribute (edge case)."""


def test_tele_returns_none_when_manager_has_no_telephone():
    bridge = WebAudioBridge(_TeleMgrNoTelephone(), MagicMock())
    assert bridge._tele() is None


def test_push_client_frame_no_op_without_tx_source():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    bridge.tx_source = None
    bridge.push_client_frame(b"ignored")


def test_push_client_frame_forwards_to_tx_source():
    tele_mgr = MagicMock()
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    mock_tx = MagicMock()
    bridge.tx_source = mock_tx
    # Mark the patch as attached so the mid-call reattach check passes.
    tele_mgr.telephone.audio_input = mock_tx
    bridge.push_client_frame(b"\x01\x02")
    mock_tx.push_pcm.assert_called_once_with(b"\x01\x02")


def test_push_client_frame_drops_during_voicemail():
    tele_mgr = MagicMock()
    tele_mgr.is_voicemail_session_active = True
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    mock_tx = MagicMock()
    bridge.tx_source = mock_tx
    bridge.push_client_frame(b"\x01\x02")
    mock_tx.push_pcm.assert_not_called()


def test_attach_client_returns_false_during_voicemail():
    tele = MagicMock()
    tele.active_call = object()
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    tele_mgr.is_voicemail_session_active = True
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    assert bridge.attach_client(MagicMock()) is False


def test_ensure_remote_tx_skips_during_voicemail():
    tele = MagicMock()
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    tele_mgr.is_voicemail_session_active = True
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge._ensure_remote_tx(tele)
    assert bridge.tx_source is None


@pytest.mark.asyncio
async def test_send_status_uses_tele_frame_ms():
    tele = MagicMock()
    tele.target_frame_time_ms = 52
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    client = AsyncMock()
    await bridge.send_status(client)
    payload = json.loads(client.send_str.await_args.args[0])
    assert payload["type"] == "web_audio.ready"
    assert payload["frame_ms"] == 52
    assert payload["required"] is False


@pytest.mark.asyncio
async def test_send_status_defaults_frame_ms_when_missing():
    tele = MagicMock(spec=["active_call"])
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    client = AsyncMock()
    await bridge.send_status(client)
    payload = json.loads(client.send_str.await_args.args[0])
    assert payload["type"] == "web_audio.ready"
    assert payload["frame_ms"] == 60


@pytest.mark.asyncio
async def test_send_status_defaults_when_no_telephone():
    bridge = WebAudioBridge(_TeleMgrNoTelephone(), MagicMock())
    client = AsyncMock()
    await bridge.send_status(client)
    payload = json.loads(client.send_str.await_args.args[0])
    assert payload["type"] == "web_audio.ready"
    assert payload["frame_ms"] == 60
    assert payload["required"] is False


@pytest.mark.asyncio
async def test_send_status_marks_required_when_force_enabled():
    bridge = WebAudioBridge(_TeleMgrNoTelephone(), MagicMock(), force_enabled=True)
    client = AsyncMock()
    await bridge.send_status(client)
    payload = json.loads(client.send_str.await_args.args[0])
    assert payload["required"] is True
    assert bridge.get_diagnostics()["force_enabled"] is True


@patch("meshchatnext.src.backend.web_audio_bridge.Pipeline")
def test_attach_client_success_wires_telephony_and_dedupes_client(mock_pipeline_cls):
    """LXST Pipeline validates sources. Mock it so we only assert bridge wiring."""
    mock_receive_pipeline = MagicMock()
    mock_pipeline_cls.return_value = mock_receive_pipeline
    tele = MagicMock()
    tele.active_call = object()
    tele.target_frame_time_ms = 48
    tele.audio_input = MagicMock()
    tele.transmit_mixer = MagicMock()
    tele.transmit_mixer.should_run = False
    tele.audio_output = MagicMock()
    tele.receive_mixer = MagicMock()
    tele.receive_pipeline = None
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge._loop = asyncio.new_event_loop()
    client = MagicMock()

    assert bridge.attach_client(client) is True
    assert client in bridge.clients
    assert isinstance(bridge.tx_source, WebAudioSource)
    assert tele.audio_input is bridge.tx_source
    tele.transmit_mixer.start.assert_called_once()
    assert bridge.rx_tee is not None
    assert tele.audio_output is bridge.rx_tee
    assert tele.receive_pipeline is mock_receive_pipeline
    mock_receive_pipeline.start.assert_called_once()
    mock_pipeline_cls.assert_called_once()
    call_kw = mock_pipeline_cls.call_args.kwargs
    assert call_kw["source"] is tele.receive_mixer
    assert call_kw["sink"] is bridge.rx_tee

    assert bridge.attach_client(client) is True
    assert len(bridge.clients) == 1
    mock_pipeline_cls.assert_called_once()
    bridge._loop.close()


@patch("meshchatnext.src.backend.web_audio_bridge.Pipeline")
def test_attach_rx_tee_includes_base_sink_when_audio_output_exists(mock_pipeline_cls):
    mock_pipeline_cls.return_value = MagicMock()
    base_out = MagicMock()
    tele = MagicMock()
    tele.active_call = object()
    tele.target_frame_time_ms = 60
    tele.audio_input = None
    tele.transmit_mixer = MagicMock()
    tele.transmit_mixer.should_run = True
    tele.audio_output = base_out
    tele.receive_mixer = MagicMock()
    tele.receive_pipeline = None
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge._loop = asyncio.new_event_loop()
    assert bridge.attach_client(MagicMock()) is True
    assert len(bridge.rx_tee.sinks) == 2
    assert bridge.rx_tee.sinks[0] is base_out
    assert bridge.rx_tee.sinks[1] is bridge.rx_sink
    bridge._loop.close()


@patch("meshchatnext.src.backend.web_audio_bridge.Pipeline")
def test_attach_rx_tee_single_sink_when_no_base_audio_output(mock_pipeline_cls):
    mock_pipeline_cls.return_value = MagicMock()
    tele = MagicMock()
    tele.active_call = object()
    tele.target_frame_time_ms = 60
    tele.audio_input = None
    tele.transmit_mixer = MagicMock()
    tele.transmit_mixer.should_run = True
    tele.audio_output = None
    tele.receive_mixer = MagicMock()
    tele.receive_pipeline = None
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge._loop = asyncio.new_event_loop()
    assert bridge.attach_client(MagicMock()) is True
    assert len(bridge.rx_tee.sinks) == 1
    assert bridge.rx_tee.sinks[0] is bridge.rx_sink
    bridge._loop.close()


def test_attach_client_returns_false_when_telephone_is_none():
    tele_mgr = MagicMock()
    tele_mgr.telephone = None
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    c = MagicMock()
    assert bridge.attach_client(c) is False
    assert c not in bridge.clients


def test_detach_client_ignores_unknown_client():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    bridge.clients.add(MagicMock())
    with patch.object(bridge, "_restore_host_audio") as restore:
        bridge.detach_client(MagicMock())
        restore.assert_not_called()


def test_detach_non_last_client_does_not_restore_host_audio():
    cfg = MagicMock()
    cfg.telephone_web_audio_allow_fallback.get.return_value = True
    bridge = WebAudioBridge(MagicMock(), cfg)
    c1, c2 = MagicMock(), MagicMock()
    bridge.clients.update({c1, c2})
    with patch.object(bridge, "_restore_host_audio") as restore:
        bridge.detach_client(c1)
        restore.assert_not_called()
        assert c2 in bridge.clients


def test_detach_last_client_restores_when_allow_fallback_enabled():
    cfg = MagicMock()
    cfg.telephone_web_audio_allow_fallback.get.return_value = True
    bridge = WebAudioBridge(MagicMock(), cfg)
    c = MagicMock()
    bridge.clients.add(c)
    with patch.object(bridge, "_restore_host_audio") as restore:
        bridge.detach_client(c)
        restore.assert_called_once()
    assert len(bridge.clients) == 0


def test_detach_last_client_skips_restore_when_allow_fallback_disabled():
    cfg = MagicMock()
    cfg.telephone_web_audio_allow_fallback.get.return_value = False
    bridge = WebAudioBridge(MagicMock(), cfg)
    c = MagicMock()
    bridge.clients.add(c)
    with patch.object(bridge, "_restore_host_audio") as restore:
        bridge.detach_client(c)
        restore.assert_not_called()


def test_on_call_ended_clears_clients_and_pipeline_handles():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    bridge.clients.update({MagicMock(), MagicMock()})
    bridge.tx_source = MagicMock()
    bridge.rx_sink = MagicMock()
    bridge.rx_tee = MagicMock()
    bridge.on_call_ended()
    assert len(bridge.clients) == 0
    assert bridge.tx_source is None
    assert bridge.rx_sink is None
    assert bridge.rx_tee is None


def test_restore_host_audio_no_telephone_is_safe():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    bridge.telephone_manager = MagicMock()
    bridge.telephone_manager.telephone = None
    bridge.rx_tee = MagicMock()
    bridge._restore_host_audio()


def test_restore_host_audio_invokes_lxst_transmit_reconfigure():
    # LXST mangles Telephone.__reconfigure_transmit_pipeline to
    # _Telephone__reconfigure_transmit_pipeline. The bridge must use that name
    # or the host mic path is never rebuilt after the last client detaches.
    # A plain object is used because MagicMock fabricates any attribute.
    class FakeTelephone:
        def __init__(self):
            self.calls = []
            self.audio_output = None
            self.receive_pipeline = None
            self.receive_mixer = None

        def _Telephone__reconfigure_transmit_pipeline(self):
            self.calls.append("reconfigure")

    tele = FakeTelephone()
    tele_mgr = MagicMock()
    tele_mgr.telephone = tele
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge._restore_host_audio()
    assert tele.calls == ["reconfigure"]


@patch("meshchatnext.src.backend.web_audio_bridge.RNS.log")
def test_ensure_remote_tx_swallows_source_init_failure(mock_log):
    tele = MagicMock()
    tele.transmit_mixer = MagicMock()
    tele.transmit_mixer.should_run = True
    tele_mgr = MagicMock()
    tele_mgr.is_voicemail_session_active = False
    bridge = WebAudioBridge(tele_mgr, MagicMock())
    bridge.tx_source = None
    with patch(
        "meshchatnext.src.backend.web_audio_bridge.WebAudioSource",
        side_effect=RuntimeError("init failed"),
    ):
        bridge._ensure_remote_tx(tele)
    assert bridge.tx_source is None
    mock_log.assert_called()


@patch("meshchatnext.src.backend.web_audio_bridge.RNS.log")
def test_ensure_rx_tee_swallows_web_audio_sink_init_failure(mock_log):
    tele = MagicMock()
    tele.audio_output = None
    tele.receive_mixer = MagicMock()
    tele.receive_pipeline = None
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    bridge.rx_sink = None
    bridge._loop = object()
    with patch(
        "meshchatnext.src.backend.web_audio_bridge.WebAudioSink",
        side_effect=RuntimeError("sink init failed"),
    ):
        bridge._ensure_rx_tee(tele)
    assert bridge.rx_sink is None
    mock_log.assert_called()


@pytest.mark.asyncio
async def test_send_bytes_to_all_detaches_stale_clients():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    healthy_client = MagicMock()
    healthy_client.send_bytes = AsyncMock(return_value=None)

    stale_client = MagicMock()
    stale_client.send_bytes = AsyncMock(side_effect=RuntimeError("socket closed"))
    bridge.clients = {healthy_client, stale_client}

    await bridge._send_bytes_to_all(b"pcm")

    healthy_client.send_bytes.assert_awaited_once_with(b"pcm")
    stale_client.send_bytes.assert_awaited_once_with(b"pcm")
    assert stale_client not in bridge.clients


@pytest.mark.asyncio
async def test_send_bytes_to_all_rechecks_policy_before_pcm_delivery():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    allowed = MagicMock()
    allowed._meshchatnext_policy_authorizer = AsyncMock(return_value=True)
    allowed.send_bytes = AsyncMock()
    allowed.close = AsyncMock()
    blocked = MagicMock()
    blocked._meshchatnext_policy_authorizer = AsyncMock(return_value=False)
    blocked.send_bytes = AsyncMock()
    blocked.close = AsyncMock()
    bridge.clients = {allowed, blocked}

    await bridge._send_bytes_to_all(b"private-pcm")

    allowed.send_bytes.assert_awaited_once_with(b"private-pcm")
    allowed.close.assert_not_awaited()
    blocked.send_bytes.assert_not_awaited()
    blocked.close.assert_awaited_once_with(code=1008)
    assert allowed in bridge.clients
    assert blocked not in bridge.clients


@pytest.mark.asyncio
async def test_send_bytes_to_all_drops_revoked_session():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    revoked_client = MagicMock()
    revoked_client.send_bytes = AsyncMock(return_value=None)
    revoked_client._meshchatnext_session_authorized = AsyncMock(return_value=False)
    bridge.clients = {revoked_client}

    await bridge._send_bytes_to_all(b"pcm")

    revoked_client.send_bytes.assert_not_awaited()
    assert revoked_client not in bridge.clients


def test_capture_restores_gain_control_for_quiet_and_loud_speech():
    np = pytest.importorskip("numpy")
    from LXST.Codecs import Raw
    from LXST.Filters import AGC

    results = []
    for amplitude in (0.03, 0.8):
        frames = []
        agc = AGC(target_level=-15)
        raw = Raw(channels=1, bitdepth=16)
        sink = types.SimpleNamespace(
            can_receive=lambda **kwargs: True,
            handle_frame=lambda frame, source, frames=frames, raw=raw: frames.append(
                raw.decode(frame)
            ),
        )
        source = WebAudioSource(target_frame_ms=60, sink=sink, filters=[agc])
        source.start()
        assert agc.target_linear == pytest.approx(10 ** (-15 / 20))
        assert agc.max_gain_linear == pytest.approx(10 ** (12 / 20))
        wave = np.sin(np.arange(2880) * 2 * np.pi * 1000 / 48000) * amplitude
        pcm = (wave * 32767).astype("<i2").tobytes()
        for _ in range(120):
            source.push_pcm(pcm)
        assert len(frames) == 120
        output = np.concatenate(frames[-20:])
        assert np.isfinite(output).all() and np.max(np.abs(output)) <= 0.751
        rms = float(np.sqrt(np.mean(output**2)))
        results.append(rms)
        if amplitude == 0.03:
            assert rms > float(np.sqrt(np.mean(wave**2))) * 2
        else:
            assert rms < 0.25
    assert results[1] / results[0] < 4


def test_source_timing_distinguishes_input_gaps_from_slow_processing():
    clock = iter([0.0, 0.001, 0.4, 0.401, 2.95, 2.951])
    source = WebAudioSource(400, _DummySink(), clock=lambda: next(clock))
    for _ in range(3):
        source.push_pcm(b"\0" * 38400)
    health = source.get_diagnostics()
    assert health["maximum_input_gap_ms"] == 2550
    assert health["maximum_push_ms"] == 1
    assert health["pcm_batches"] == health["enqueued_frames"] == 3
    assert health["pcm_bytes"] == 115200
    assert all(type(value) in (int, float) for value in health.values())


def test_source_timing_reports_slow_processing_and_ignores_idle_between_calls():
    now = [0.0]

    class SlowSink(_DummySink):
        def handle_frame(self, frame, source):
            now[0] += 2.5
            super().handle_frame(frame, source)

    source = WebAudioSource(400, SlowSink(), clock=lambda: now[0])
    source.push_pcm(b"\0" * 38400)
    assert source.get_diagnostics()["maximum_push_ms"] == 2500
    source.stop()
    now[0] = 1000.0
    source.push_pcm(b"\0" * 38400)
    health = source.get_diagnostics()
    assert health["maximum_input_gap_ms"] == 0
    assert health["enqueued_frames"] == 2
    bridge = WebAudioBridge(types.SimpleNamespace(telephone=None), None)
    bridge.tx_source = source
    assert bridge.get_diagnostics()["transmit"] == health


def test_source_timing_does_not_count_rejected_or_empty_batches():
    source = WebAudioSource(60, _DummySink(), clock=lambda: 1.0)
    for pcm in (None, b"", b"\0" * (WebAudioSource.MAX_PCM_BYTES + 1)):
        source.push_pcm(pcm)
    health = source.get_diagnostics()
    assert health["pcm_batches"] == health["pcm_bytes"] == 0
    assert health["maximum_input_gap_ms"] == health["maximum_push_ms"] == 0


@pytest.mark.asyncio
async def test_http_audio_without_installed_session_guard_fails_closed():
    bridge = WebAudioBridge(MagicMock(), MagicMock())
    client = MagicMock()
    client._meshchatnext_request = object()
    client.send_bytes = AsyncMock()
    client.close = AsyncMock()
    bridge.clients = {client}
    await bridge._send_bytes_to_all(b"private")
    client.send_bytes.assert_not_awaited()
    client.close.assert_awaited_once_with(code=1008)
    assert not bridge.clients
