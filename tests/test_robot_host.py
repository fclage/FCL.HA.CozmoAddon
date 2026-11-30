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
