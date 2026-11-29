"""Per-client stream shaping (api.stream_filter) and the power summary."""

from cyberpunk_computer.api.power_summary import compute_power_summary
from cyberpunk_computer.api.stream_filter import (
    StreamSubscription, apply_merge_patch, merge_patch,
)
from cyberpunk_computer.metrics import MetricsDatabase


def env(state, ts=1.0):
    return {"type": "state", "ts": ts, "state": state}


def test_no_params_is_the_legacy_full_1hz_feed():
    sub = StreamSubscription.from_params({})
    s = {"a": 1, "b": {"c": 2}}
    assert sub.shape(env(s), 0.0) == env(s)
    assert sub.shape(env(s, 2.0), 1.0) == env(s, 2.0)


def test_keys_and_interval():
    sub = StreamSubscription.from_params({"keys": "powerbox,hosts", "interval": "5", "token": "x"})
    full = {"powerbox": {"v": 12}, "hosts": {}, "diagnostics": {"big": "x" * 100}}
    assert sub.shape(env(full), 0.0)["state"] == {"powerbox": {"v": 12}, "hosts": {}}
    assert sub.shape(env(full), 3.0) is None
    assert sub.shape(env(full), 5.0) is not None


def test_interval_is_clamped():
    assert StreamSubscription.from_params({"interval": "0.01"}).interval_s == 1.0
    assert StreamSubscription.from_params({"interval": "900"}).interval_s == 60.0
    assert StreamSubscription.from_params({"interval": "nan"}).interval_s == 1.0


def test_delta_patches_rebuild_the_selected_state():
    sub = StreamSubscription.from_params({"delta": "1"})
    states = [
        {"pb": {"v": 12.0, "relays": [1, 0], "x": None}, "hosts": {"poco": {"t": 1}}},
        {"pb": {"v": 12.1, "relays": [1, 1], "x": None}, "hosts": {"poco": {"t": 1}}},
        {"pb": {"v": 12.1, "relays": [1, 1], "x": 3}, "hosts": {"poco": None}},
        {"pb": {}, "hosts": {"poco": {"t": 2}}, "new": [1]},
    ]
    client = None
    for i, s in enumerate(states):
        msg = sub.shape(env(s), float(i))
        if "state" in msg:
            client = msg["state"]
        else:
            client = apply_merge_patch(client, msg["patch"])
        expect = {k: v for k, v in s.items()}
        # null leaves are deleted on the client
        assert apply_merge_patch({}, client) == apply_merge_patch({}, expect)
    assert sub.shape(env(states[-1]), 9.0)["patch"] == {}


def test_resubscribe_resends_full_state():
    sub = StreamSubscription.from_params({"delta": "1", "interval": "10"})
    s = {"a": 1, "b": 2}
    sub.shape(env(s), 0.0)
    sub.update({"keys": ["b"]})
    assert sub.shape(env(s), 0.5) == {"type": "state", "ts": 1.0, "state": {"b": 2}}


def test_events_always_pass():
    sub = StreamSubscription.from_params({"keys": "a", "interval": "60"})
    sub.shape(env({"a": 1}), 0.0)
    e = {"type": "event", "ts": 1.0, "name": "x", "data": {}}
    assert sub.shape(e, 0.1) == e


def test_merge_patch_minimal():
    assert merge_patch({"a": {"b": 1, "c": 2}}, {"a": {"b": 1, "c": 3}}) == {"a": {"c": 3}}
    assert merge_patch({"a": 1}, {"a": 1}) == {}


def test_power_summary_keeps_the_sign(tmp_path):
    """Stack power > 0 = drawn from the battery, < 0 = solar charging it."""
    db = MetricsDatabase(str(tmp_path / "m.db"))
    conn = db.connect()
    now = 1_800_000_000.0
    samples = []
    for i in range(7200):  # 2 h at 1 Hz: first hour 6 W drawn, second hour 4 W charged
        t = now - 7200 + i
        stack = 6.0 if i < 3600 else -4.0
        samples += [("powerbox_power", t, stack), ("poco_power", t, 4.0), ("powerbox_voltage", t, 12.5)]
    db.write_samples(conn, samples)
    db.rollup(conn, now=now + 120)
    out = compute_power_summary(db, conn, now)
    assert out["stack"]["avg_1m"] == -4.0 and out["stack"]["avg_1h"] == -4.0
    assert abs(out["stack"]["avg_24h"] - 1.0) < 0.05
    assert out["poco"]["avg_5m"] == 4.0
    assert 5.8 < out["consumed_24h_wh"] < 6.2
    assert 3.8 < out["charged_24h_wh"] < 4.2
    assert 1.8 < out["energy_24h_wh"] < 2.2
    assert out["voltage_min_24h"] == 12.5
    pw = out["power_24h"]
    assert pw[0][1] == 6.0 and pw[-1][1] == -4.0
    assert 8 <= len(out["voltage_24h"]) <= 9 and out["voltage_24h"][0][1] == 12.5


def test_power_summary_splits_parked_from_acc(tmp_path):
    """Key-off (on the 12 V battery) energy is reported apart from ACC-on time."""
    db = MetricsDatabase(str(tmp_path / "m.db"))
    conn = db.connect()
    now = 1_800_000_000.0
    samples = []
    for i in range(10800):  # 1 h parked 6 W, 1 h ACC 20 W, 1 h parked solar -4 W
        t = now - 10800 + i
        acc = 1.0 if 3600 <= i < 7200 else 0.0
        stack = 20.0 if acc else (6.0 if i < 3600 else -4.0)
        samples += [("powerbox_power", t, stack), ("powerbox_acc", t, acc),
                    ("powerbox_current", t, stack / 12.5)]
    db.write_samples(conn, samples)
    db.rollup(conn, now=now + 120)
    out = compute_power_summary(db, conn, now)
    pk, ac = out["parked"], out["acc"]
    assert 1.9 < pk["hours"] < 2.1 and 0.9 < ac["hours"] < 1.1
    assert 5.8 < pk["consumed_wh"] < 6.2 and 3.8 < pk["charged_wh"] < 4.2
    assert 1.8 < pk["net_wh"] < 2.2 and 0.9 < pk["avg_w"] < 1.1
    assert 70 < pk["avg_ma"] < 90
    assert 19.5 < ac["consumed_wh"] < 20.5 and ac["charged_wh"] == 0.0
    assert 19.5 < ac["avg_w"] < 20.5
    assert abs(pk["net_wh"] + ac["net_wh"] - out["energy_24h_wh"]) < 0.2
    assert {v for _, v in out["acc_24h"]} == {0.0, 1.0}


def test_power_summary_without_acc_history_is_all_parked(tmp_path):
    db = MetricsDatabase(str(tmp_path / "m.db"))
    conn = db.connect()
    now = 1_800_000_000.0
    db.write_samples(conn, [("powerbox_power", now - 3600 + i, 5.0) for i in range(3600)])
    db.rollup(conn, now=now + 120)
    out = compute_power_summary(db, conn, now)
    assert 4.8 < out["parked"]["consumed_wh"] < 5.2 and out["parked"]["avg_ma"] is None
    assert out["acc"]["hours"] == 0.0 and out["acc"]["net_wh"] is None
