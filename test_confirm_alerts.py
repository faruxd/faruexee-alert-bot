"""Confirmation alerts (CONFIRM_ALERTS in faruexee_alert_bot.py) — the notebook sketch as tests.

Run: python -m pytest test_confirm_alerts.py
"""
import os
import random
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import faruexee_alert_bot as bot
except ModuleNotFoundError:            # flask (keep_alive) not installed locally
    stub = types.ModuleType("keep_alive")
    stub.keep_alive = lambda: None
    sys.modules["keep_alive"] = stub
    import faruexee_alert_bot as bot

H = 3_600_000
SUPPLY = {"top": 11.0, "bot": 10.0, "ts": "0", "entry": 10.0, "sl": 11.5, "tp1": 9.0, "tp2": None, "tp3": None}
DEMAND = {"top": 10.0, "bot": 9.0, "ts": "0", "entry": 10.0, "sl": 8.5, "tp1": 11.0, "tp2": None, "tp3": None}


def candles(*ohlc):
    """Bitget-style rows (strings), oldest first, plus a live candle at the end (ignored)."""
    rows = [[str(k * H), str(o), str(h), str(l), str(c), "1"] for k, (o, h, l, c) in enumerate(ohlc)]
    rows.append([str(len(ohlc) * H), "1", "1", "1", "1", "1"])
    return rows


def confirm(side, zone, *ohlc, tap=0):
    return bot.find_confirmations(candles(*ohlc), [(side, zone, tap)])


# ── supply zones: the three drawings ──

def test_drawing_1_green_tap_then_red_close_inside_alerts():
    out = confirm("sell", SUPPLY,
                  (9.6, 10.3, 9.5, 10.2),       # green candle taps the zone
                  (10.4, 10.5, 10.1, 10.15))    # red, body 0.25 > wicks 0.10 + 0.05, closes inside
    assert len(out) == 1
    assert out[0]["side"] == "sell" and out[0]["waited"] == 1
    assert out[0]["confirm_close"] == 10.15 and out[0]["confirm_ts"] == H


def test_drawing_2_close_above_the_zone_means_no_alert():
    assert confirm("sell", SUPPLY,
                   (9.6, 10.5, 9.5, 10.4),      # tap
                   (10.4, 11.6, 10.3, 11.5),    # closes above the zone: cancelled
                   (11.5, 11.5, 10.2, 10.3)) == []   # a later strong red no longer counts


def test_drawing_3_wick_above_the_zone_is_allowed_and_tap_candle_can_confirm():
    out = confirm("sell", SUPPLY, (10.95, 11.2, 10.3, 10.35))   # wick to 11.2, body 0.6 > 0.25 + 0.05
    assert len(out) == 1 and out[0]["waited"] == 0


# ── body vs wicks ──

def test_body_must_beat_both_wicks_added_together():
    assert confirm("sell", SUPPLY, (10.8, 11.2, 9.9, 10.3)) == []   # body 0.5 < wicks 0.4 + 0.4


def test_body_equal_to_wicks_is_not_enough():
    assert not bot.is_strong_close(10.5, 10.75, 10.0, 10.25, "sell")   # body 0.25 = wicks 0.25
    assert bot.is_strong_close(10.5, 10.6, 10.0, 10.1, "sell")


def test_green_candle_never_confirms_a_supply_zone():
    assert confirm("sell", SUPPLY, (10.1, 10.6, 10.05, 10.55)) == []


# ── where the close may be, and when ──

def test_strong_red_close_below_the_zone_counts():
    assert len(confirm("sell", SUPPLY, (10.6, 10.7, 9.4, 9.5))) == 1


def test_red_candle_that_never_reaches_the_zone_does_not_count():
    out = confirm("sell", SUPPLY,
                  (9.6, 10.3, 9.5, 10.2),       # tap
                  (9.0, 9.05, 8.0, 8.1),        # strong red, but far below the zone
                  (10.4, 10.5, 10.1, 10.15))    # back in the zone, strong red: this one
    assert len(out) == 1 and out[0]["waited"] == 2


def test_only_the_last_closed_candle_alerts():
    # confirmed one candle ago: that was the previous run's alert, not this one's
    assert confirm("sell", SUPPLY,
                   (9.6, 10.3, 9.5, 10.2),
                   (10.4, 10.5, 10.1, 10.15),
                   (10.1, 10.2, 9.9, 10.0)) == []


def test_no_time_limit():
    waiting = [(9.6, 9.9, 9.5, 9.8)] * 50       # 50 candles below the zone, no confirmation
    out = confirm("sell", SUPPLY, (9.6, 10.3, 9.5, 10.2), *waiting, (10.4, 10.5, 10.1, 10.15))
    assert len(out) == 1 and out[0]["waited"] == 51


# ── demand zones: mirror image ──

def test_demand_strong_green_close_alerts():
    out = confirm("buy", DEMAND,
                  (10.4, 10.5, 9.8, 9.9),       # red candle taps the zone
                  (9.6, 9.95, 9.55, 9.9))       # green, body 0.3 > wicks 0.05 + 0.05
    assert len(out) == 1 and out[0]["side"] == "buy" and out[0]["zone_id"] == "demand_0_10.0"


def test_demand_close_below_the_zone_cancels():
    assert confirm("buy", DEMAND, (9.5, 9.6, 8.7, 8.8), (8.8, 9.9, 8.75, 9.85)) == []


# ── one alert per side ──

def test_closest_zone_wins_when_two_confirm_on_the_same_candle():
    near = dict(SUPPLY, top=10.6, bot=10.2, ts="1")
    rows = candles((10.45, 10.5, 10.0, 10.05))   # red, body 0.40 > wicks 0.05 + 0.05; reaches both
    out = bot.find_confirmations(rows, [("sell", SUPPLY, 0), ("sell", near, 0)])
    assert len(out) == 1 and out[0]["zone_bot"] == 10.0     # lowest supply bottom, as Fix A


# ── run_indicator: the new tap_log hook changes nothing ──

def random_candles(seed, n=300):
    rng, price, rows = random.Random(seed), 100.0, []
    for k in range(n):
        big = rng.random() < 0.08
        o = price
        c = max(1.0, price + rng.gauss(0, 3.0 if big else 0.6))
        h = max(o, c) + abs(rng.gauss(0, 0.3))
        l = min(o, c) - abs(rng.gauss(0, 0.3))
        v = rng.uniform(80, 120) * (3 if big else 1)
        rows.append([str(k * H), f"{o:.4f}", f"{h:.4f}", f"{l:.4f}", f"{c:.4f}", f"{v:.2f}"])
        price = c
    return rows


def test_tap_log_does_not_change_run_indicator_output():
    logged = 0
    for seed in range(60):
        rows = random_candles(seed)
        log = []
        assert bot.run_indicator(rows) == bot.run_indicator(rows, tap_log=log)
        active = {z["zone_id"] for z in bot.run_indicator(rows)[0]}
        for side, z, i in log:                   # a logged zone was consumed by its tap
            key = z["top"] if side == "buy" else z["bot"]
            assert f"{'demand' if side == 'buy' else 'supply'}_{z['ts']}_{round(key, 6)}" not in active
            assert i > z["bar"]
        logged += len(log)
    assert logged > 0                            # the hook was actually exercised


# ── process_confirmations: startup, de-duplication, retries ──

def test_startup_records_silently_then_never_repeats(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "CONFIRM_STATE_FILE", str(tmp_path / "confirm_state.json"))
    monkeypatch.setattr(bot, "send_discord_confirm_alert", lambda s, tf, c: sent.append(c) or True)
    rows = candles((9.6, 10.3, 9.5, 10.2), (10.4, 10.5, 10.1, 10.15))
    log = [("sell", SUPPLY, 0)]
    state = {}

    monkeypatch.setattr(bot, "_is_first_run", True)
    assert bot.process_confirmations("BTCUSDT", "1H", rows, log, state) == 0 and sent == []
    monkeypatch.setattr(bot, "_is_first_run", False)
    assert bot.process_confirmations("BTCUSDT", "1H", rows, log, state) == 0 and sent == []
    assert bot.load_confirm_state() == state      # persisted


def test_alert_sent_once_and_failed_send_is_retried(tmp_path, monkeypatch):
    results = [False, True]
    sent = []

    def fake_send(symbol, tf, conf):
        sent.append(conf)
        return results.pop(0)

    monkeypatch.setattr(bot, "CONFIRM_STATE_FILE", str(tmp_path / "confirm_state.json"))
    monkeypatch.setattr(bot, "send_discord_confirm_alert", fake_send)
    monkeypatch.setattr(bot, "_is_first_run", False)
    rows = candles((9.6, 10.3, 9.5, 10.2), (10.4, 10.5, 10.1, 10.15))
    log, state = [("sell", SUPPLY, 0)], {}

    assert bot.process_confirmations("ETHUSDT", "4H", rows, log, state) == 0   # send failed
    assert bot.process_confirmations("ETHUSDT", "4H", rows, log, state) == 1   # retried, sent
    assert bot.process_confirmations("ETHUSDT", "4H", rows, log, state) == 0   # not again
    assert len(sent) == 2 and list(state) == [f"ETHUSDT|4H|sell|{H}"]


def test_old_records_are_forgotten(tmp_path, monkeypatch):
    path = tmp_path / "confirm_state.json"
    monkeypatch.setattr(bot, "CONFIRM_STATE_FILE", str(path))
    bot.save_confirm_state({"old": {"saved_at": 0}, "new": {"saved_at": 9e12}})
    assert list(bot.load_confirm_state()) == ["new"]
    path.write_text("not json")
    assert bot.load_confirm_state() == {}         # a broken file never stops the bot
