import subprocess
import sys
import types

import pytest

from companion.robot import RobotSession


def test_reachable_uses_the_sdk_address_when_host_is_blank(monkeypatch) -> None:
    session = RobotSession({"robot_host": ""})
    seen: dict[str, list[str]] = {}

    def fake_run(cmd, **_kwargs):
        seen["cmd"] = cmd

        class _Proc:
            returncode = 0

        return _Proc()

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert session._robot_reachable() is True
    assert seen["cmd"][-1] == "172.31.1.1"


def test_connect_uses_the_sdk_address_when_host_is_blank(monkeypatch) -> None:
    session = RobotSession({"robot_host": "", "dry_run": False})
    captured: dict[str, tuple] = {}

    class _Client:
        def __init__(self, robot_addr, **_kwargs) -> None:
            captured["addr"] = robot_addr
            raise RuntimeError("stop before the network")

    fake = types.ModuleType("pycozmo")
    fake.Client = _Client
    monkeypatch.setitem(sys.modules, "pycozmo", fake)
    with pytest.raises(RuntimeError, match="stop before the network"):
        session._do_connect()
    assert captured["addr"] == ("172.31.1.1", 5551)


def test_connecting_flag_resets_when_connect_fails(monkeypatch) -> None:
    session = RobotSession({"robot_host": "", "dry_run": False})
    assert session._connecting is False

    class _Client:
        def __init__(self, robot_addr, **_kwargs) -> None:
            raise RuntimeError("boom")

    fake = types.ModuleType("pycozmo")
    fake.Client = _Client
    monkeypatch.setitem(sys.modules, "pycozmo", fake)
    with pytest.raises(RuntimeError, match="boom"):
        session._do_connect()
    assert session._connecting is False


def test_reconnect_loop_skips_while_connecting(monkeypatch) -> None:
    import time

    session = RobotSession({"dry_run": False})
    session._connecting = True
    session._connected = False
    session._last_link_action = 0.0
    submitted: list[str] = []
    session.submit = lambda cmd, **_kw: submitted.append(cmd)
    calls = 0

    def fake_sleep(_sec: float) -> None:
        nonlocal calls
        if calls > 0:
            session._stop.set()
        calls += 1

    monkeypatch.setattr(time, "sleep", fake_sleep)
    monkeypatch.setattr(
        session,
        "_robot_reachable",
        lambda: (_ for _ in ()).throw(AssertionError("should not probe while connecting")),
    )
    session._reconnect_loop()
    assert submitted == []


def test_do_connect_skips_duplicate_when_session_fresh(monkeypatch) -> None:
    import time

    session = RobotSession({"dry_run": False})
    session._connected = True
    session._last_state_ts = time.time()
    session._raise_on_connect = False
    monkeypatch.setattr(
        session,
        "_do_disconnect",
        lambda: (_ for _ in ()).throw(AssertionError("should not disconnect healthy session")),
    )
    session._do_connect()
    assert session._connecting is False
    assert session._connected is True


def test_anims_loaded_before_start_and_cached_across_reconnects(monkeypatch) -> None:
    session = RobotSession({"robot_host": "", "dry_run": False})
    events: list[str] = []
    load_calls = 0

    class _FakeCli:
        robot_status = 0
        _clip_metadata = None
        _clips = None
        animation_groups = None

        def __init__(self, robot_addr, **_kwargs) -> None:
            events.append("init")

        def load_anims(self) -> None:
            nonlocal load_calls
            load_calls += 1
            events.append("load_anims")
            self._clip_metadata = {"anim_wave": object()}
            self._clips = {}
            self.animation_groups = {"grp_happy": object()}

        def get_anim_names(self):
            return set((self._clip_metadata or {}).keys())

        def start(self) -> None:
            events.append("start")

        def connect(self) -> None:
            events.append("connect")

        def wait_for_robot(self, timeout=10.0) -> None:
            events.append("wait")

        def add_handler(self, *_args) -> None:
            pass

        def set_volume(self, *_args) -> None:
            pass

        def set_head_angle(self, *_args) -> None:
            pass

        def disconnect(self) -> None:
            pass

        def stop(self) -> None:
            pass

    fake_robot_mod = types.SimpleNamespace(
        RobotStatusFlag=types.SimpleNamespace(IS_ON_CHARGER=1),
        MAX_HEAD_ANGLE=types.SimpleNamespace(radians=0.5),
        MIN_HEAD_ANGLE=types.SimpleNamespace(radians=-0.5),
    )
    fake_pycozmo = types.ModuleType("pycozmo")
    fake_pycozmo.Client = _FakeCli
    fake_pycozmo.robot = fake_robot_mod
    fake_pycozmo.event = types.SimpleNamespace(
        EvtNewRawCameraImage="img",
        EvtRobotStateUpdated="state",
        EvtRobotChargingChange="chg",
        EvtCliffDetectedChange="cliff",
        EvtAnimationCompleted="anim",
    )
    fake_pycozmo.protocol_encoder = types.SimpleNamespace(
        ButtonPressed="btn",
        ObjectAvailable="obj_avail",
        ObjectConnectionState="obj_link",
        ObjectPowerLevel="obj_pwr",
        ObjectTapped="obj_tap",
    )
    monkeypatch.setitem(sys.modules, "pycozmo", fake_pycozmo)
    monkeypatch.setitem(sys.modules, "pycozmo.robot", fake_robot_mod)
    monkeypatch.setattr(session, "_paint_face", lambda: None)
    monkeypatch.setattr(session, "_open_camera", lambda _c: None)
    monkeypatch.setattr(session, "submit", lambda *_a, **_kw: None)

    session._do_connect()
    assert load_calls == 1
    assert events[:5] == ["init", "load_anims", "start", "connect", "wait"]

    events.clear()
    session._last_state_ts = 0.0
    session._connected = False
    session._do_connect()
    assert load_calls == 1
    assert events[:4] == ["init", "start", "connect", "wait"]
    assert session._anim_names == ["anim_wave"]
    assert session._anim_groups == ["grp_happy"]


def test_reconnect_loop_auto_wakes_when_ap_returns_after_sleep(monkeypatch) -> None:
    import time

    session = RobotSession({"dry_run": False})
    session._sleeping = True
    session._sleep_since = time.time() - 45.0
    submitted: list[str] = []
    session.submit = lambda cmd, **_kw: submitted.append(cmd)
    calls = 0

    def fake_sleep(_sec: float) -> None:
        nonlocal calls
        if calls > 0:
            session._stop.set()
        calls += 1

    monkeypatch.setattr(time, "sleep", fake_sleep)
    monkeypatch.setattr(session, "_robot_reachable", lambda: True)
    session._reconnect_loop()
    assert submitted == ["connect"]
    assert session._sleeping is False
    assert session._sleep_since == 0.0


def test_reconnect_loop_stays_asleep_during_initial_power_off_grace(monkeypatch) -> None:
    import time

    session = RobotSession({"dry_run": False})
    session._sleeping = True
    session._sleep_since = time.time() - 5.0
    submitted: list[str] = []
    session.submit = lambda cmd, **_kw: submitted.append(cmd)
    calls = 0

    def fake_sleep(_sec: float) -> None:
        nonlocal calls
        if calls > 0:
            session._stop.set()
        calls += 1

    monkeypatch.setattr(time, "sleep", fake_sleep)
    monkeypatch.setattr(
        session,
        "_robot_reachable",
        lambda: (_ for _ in ()).throw(AssertionError("should not wake during grace window")),
    )
    session._reconnect_loop()
    assert submitted == []
    assert session._sleeping is True
