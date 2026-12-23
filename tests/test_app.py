import json
import os
import sqlite3
import types

import pytest


def rows(nids, sql, *params):
    conn = sqlite3.connect(nids.DB_PATH)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


@pytest.fixture
def line(nids, monkeypatch):
    """เปิด LINE จำลอง เพดาน 1 ข้อความต่อวัน คืนรายการข้อความที่ถูกส่ง"""
    sent = []

    def post(url, headers=None, json=None, timeout=None):
        sent.append(json["messages"][0]["text"])
        return types.SimpleNamespace(status_code=200, text="")
    monkeypatch.setattr(nids.requests, "post", post)
    monkeypatch.setattr(nids, "LINE_CHANNEL_ACCESS_TOKEN", "token")
    monkeypatch.setattr(nids, "LINE_USER_ID", "user")
    monkeypatch.setattr(nids, "LINE_MAX_PER_DAY", 1)
    monkeypatch.setattr(nids, "_line_day", {"date": "", "count": 0})
    monkeypatch.setattr(nids, "_line_last_sent", {})
    conn = sqlite3.connect(nids.DB_PATH)
    conn.execute("DELETE FROM notifications")
    conn.commit()
    conn.close()
    return sent


def statuses(nids):
    return [r[0] for r in rows(nids, "SELECT status FROM notifications ORDER BY id")]


def test_app_module_is_the_flask_app(nids):
    assert nids.__file__.endswith("app.py")


def test_api_requires_login(nids):
    assert nids.app.test_client().get("/api/stats").status_code == 401


def test_cross_origin_post_is_rejected(client):
    assert client.post("/api/incidents/purge", headers={"Origin": "http://evil.example"}).status_code == 403


@pytest.mark.parametrize("page", ["dashboard", "live-monitoring", "incidents", "notifications", "train", "settings", "profile"])
def test_pages_open(client, page):
    assert client.get("/" + page).status_code == 200


def test_replay_logs_only_medium_and_high(nids, client):
    before = rows(nids, "SELECT COUNT(*) FROM incident_logs")[0][0]
    results = [client.post("/api/simulate_traffic").get_json() for _ in range(30)]
    expected = sum(r["risk_level"] in ("Medium", "High") for r in results)
    assert expected > 0
    assert rows(nids, "SELECT COUNT(*) FROM incident_logs")[0][0] - before == expected


def test_digest_over_daily_cap_is_recorded(nids, line):
    assert nids.send_line_alert("first", digest=True) is True
    assert nids.send_line_alert("second", digest=True) is False
    assert line == ["first"]
    assert statuses(nids) == ["success", "skipped"]


def test_skipped_message_can_be_resent(nids, client, line):
    nids.send_line_alert("first", digest=True)
    nids.send_line_alert("second", digest=True)
    skipped = rows(nids, "SELECT id FROM notifications WHERE status = 'skipped'")[0][0]
    assert client.post(f"/api/notifications/resend/{skipped}").get_json()["success"] is True
    assert line == ["first", "second"]


def test_immediate_mode_does_not_flood_history(nids, line):
    nids.send_line_alert("ddos", attack_type="DDoS")
    for _ in range(5):
        nids.send_line_alert("ddos", attack_type="DDoS")      # cooldown: ไม่บันทึก
        nids.send_line_alert("bot", attack_type="Bot")        # ครบเพดาน: บันทึกครั้งเดียวต่อช่วง cooldown
    assert line == ["ddos"]
    assert statuses(nids) == ["success", "skipped"]


def test_reset_admin_ends_existing_sessions(nids, client, monkeypatch):
    import reset_admin
    from conftest import ADMIN_PASSWORD
    assert client.get("/api/stats").status_code == 200
    monkeypatch.setattr(reset_admin, "DB_PATH", nids.DB_PATH)
    monkeypatch.setattr("builtins.input", lambda *_: "admin@nids.local")
    monkeypatch.setattr(reset_admin.getpass, "getpass", lambda *_: ADMIN_PASSWORD)
    assert reset_admin.main() == 0
    assert client.get("/api/stats").status_code == 401


def test_existing_model_is_registered_once(nids, client):
    path = os.path.join(nids.MODEL_DIR, "test_metrics.json")
    m = {"Accuracy": 0.9, "Precision": 0.8, "Recall": 0.7, "F1": 0.6}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({n: m for n in ("Hybrid (RF -> IF)", "Random Forest", "Isolation Forest")}, f)
    try:
        assert rows(nids, "SELECT COUNT(*) FROM models")[0][0] == 0
        nids.register_existing_model()
        nids.register_existing_model()
        assert rows(nids, "SELECT COUNT(*) FROM models")[0][0] == 3
        info = client.get("/api/system/info").get_json()
        trained = info["trained_at"].replace("-", "").replace(":", "").replace("T", "-")
        assert info["model_tag"] == f"hybrid-{trained}"
    finally:
        os.remove(path)
        conn = sqlite3.connect(nids.DB_PATH)
        conn.execute("DELETE FROM models")
        conn.commit()
        conn.close()
