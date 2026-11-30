from companion.wifi import (
    PROFILE,
    filter_unbound_wifi,
    is_cozmo_ssid,
    parse_default_route_iface,
    parse_nmcli_devices,
    pick_wifi_iface,
    reject_default_route_iface,
)


def test_cozmo_ssid_pattern() -> None:
    assert is_cozmo_ssid("Cozmo_ABCDEF")
    assert is_cozmo_ssid("cozmo_abcd")
    assert not is_cozmo_ssid("HomeLAN")
    assert not is_cozmo_ssid("Cozmo")
    assert not is_cozmo_ssid("")


def test_parse_nmcli_devices() -> None:
    text = "\n".join(
        [
            "eth0:ethernet:connected:Wired",
            "wlan0:wifi:connected:HomeLAN",
            "wlan1:wifi:disconnected:",
        ]
    )
    rows = parse_nmcli_devices(text)
    assert [r["iface"] for r in rows] == ["eth0", "wlan0", "wlan1"]
    assert rows[2]["type"] == "wifi"
    assert rows[2]["connection"] is None


def test_parse_default_route_iface() -> None:
    assert parse_default_route_iface("default via 192.168.1.1 dev eth0 proto dhcp") == "eth0"
    assert parse_default_route_iface("") is None


def test_pick_wifi_iface_prefers_explicit() -> None:
    assert pick_wifi_iface("wlan1") == "wlan1"


def test_filter_unbound_skips_default_route_and_foreign_ssid() -> None:
    devices = [
        {"iface": "wlan0", "type": "wifi", "state": "connected", "connection": "HomeLAN"},
        {"iface": "wlan1", "type": "wifi", "state": "disconnected", "connection": None},
        {"iface": "wlan2", "type": "wifi", "state": "connected", "connection": PROFILE},
        {"iface": "wlan3", "type": "wifi", "state": "connected", "connection": "Cozmo_ABCDEF"},
    ]
    unbound = filter_unbound_wifi(devices, default_if="wlan0")
    assert [r["iface"] for r in unbound] == ["wlan1", "wlan2", "wlan3"]
    skipped_dongle = filter_unbound_wifi(devices, default_if="wlan1")
    assert [r["iface"] for r in skipped_dongle] == ["wlan2", "wlan3"]
    only_uplink = filter_unbound_wifi(
        [{"iface": "wlan0", "type": "wifi", "state": "disconnected", "connection": None}],
        default_if="wlan0",
    )
    assert only_uplink == []


def test_reject_default_route_iface() -> None:
    assert reject_default_route_iface("wlan0", "wlan0")
    assert "default route" in (reject_default_route_iface("wlan0", "wlan0") or "")
    assert reject_default_route_iface("wlan1", "wlan0") is None
    assert reject_default_route_iface("wlan1", None) is None


def test_profile_pins_mtu_1500(monkeypatch) -> None:
    from companion import wifi

    calls = []

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_nmcli(*args, timeout=20):
        calls.append(args)
        return Done()

    monkeypatch.setattr(wifi, "_nmcli", fake_nmcli)
    monkeypatch.setattr(wifi, "_profile_exists", lambda: True)
    ok, _ = wifi._ensure_profile("wlan9", "Cozmo_ABC123", "")
    assert ok
    modify = [c for c in calls if c[:2] == ("connection", "modify")]
    assert modify, calls
    args = list(modify[0])
    assert args[args.index("802-11-wireless.mtu") + 1] == "1500"


def test_iw_bssid_parses_connected_mac(monkeypatch) -> None:
    from companion import wifi

    class Done:
        returncode = 0
        stdout = "Connected to 5e:cf:7f:48:21:46 (on wlan0)\n\tSSID: Cozmo_ABCDEF\n"
        stderr = ""

    monkeypatch.setattr(wifi.shutil, "which", lambda _c: "/sbin/iw")
    monkeypatch.setattr(wifi, "_run", lambda *_a, **_kw: Done())
    assert wifi._iw_bssid("wlan0") == "5E:CF:7F:48:21:46"


def test_profile_pins_bssid_autoconnect_and_no_mac_rand(monkeypatch) -> None:
    from companion import wifi

    calls = []

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_nmcli(*args, timeout=20):
        calls.append(args)
        return Done()

    monkeypatch.setattr(wifi, "_nmcli", fake_nmcli)
    monkeypatch.setattr(wifi, "_profile_exists", lambda: True)
    ok, _ = wifi._ensure_profile("wlan9", "Cozmo_ABC123", "", bssid="5e:cf:7f:48:21:46")
    assert ok
    args = list(calls[0])
    assert args[args.index("connection.autoconnect") + 1] == "yes"
    assert args[args.index("connection.autoconnect-retries") + 1] == "0"
    assert args[args.index("802-11-wireless.mac-address-randomization") + 1] == "1"
    assert args[args.index("802-11-wireless.bssid") + 1] == "5E:CF:7F:48:21:46"
