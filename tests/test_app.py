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


@pytest.mark.parametrize("path, status", [("/login", 200), ("/forgot-password", 200), ("/reset-password/bad", 400), ("/verify-email/bad", 400)])
def test_public_pages_have_theme_toggle(nids, path, status):
    r = nids.app.test_client().get(path)
    html = r.get_data(as_text=True)
    assert r.status_code == status
    assert "js/ui.js" in html and "data-theme-toggle" in html


def test_verify_page_escapes_message(nids):
    with nids.app.test_request_context():
        html, status = nids._verify_page(True, "<b>x</b>")
    assert status == 200 and "&lt;b&gt;x" in html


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


@pytest.fixture
def digest(nids, line, monkeypatch):
    """บัฟเฟอร์ว่าง นาฬิกาจำลอง และอีเมลจำลอง คืน object ที่มี line, mail, add(), unknown(), tick(วินาที)"""
    clock = types.SimpleNamespace(now=1000.0)
    mail, ids = [], iter(range(1, 1000))
    monkeypatch.setattr(nids, "_digest_thread", object())
    monkeypatch.setattr(nids, "time", types.SimpleNamespace(monotonic=lambda: clock.now, strftime=lambda f: "2026-01-01"))
    monkeypatch.setattr(nids, "LINE_MAX_PER_DAY", 10)
    monkeypatch.setattr(nids, "EMAIL_ENABLED", True)
    monkeypatch.setattr(nids, "_email_executor", types.SimpleNamespace(submit=lambda fn, subject, *a: mail.append(subject)))
    monkeypatch.setattr(nids, "save_notification_to_db", lambda *a, **k: None)
    for name in ("_digest", "_line_pending", "_unknown"):
        monkeypatch.setattr(nids, name, nids._digest_empty())
    monkeypatch.setattr(nids, "_line_reported", {})
    monkeypatch.setattr(nids, "_line_errors", 0)
    monkeypatch.setattr(nids, "_unknown_since", None)

    def tick(sec):
        clock.now += sec
        nids._unknown_flush()
        nids._digest_flush()
    return types.SimpleNamespace(
        line=line, mail=mail, tick=tick,
        add=lambda kind: nids.digest_add("ts", kind, "1.1.1.1", "2.2.2.2", 90, next(ids)),
        unknown=lambda: nids.unknown_add("ts", "Unknown Anomaly", "1.1.1.1", "2.2.2.2", 60, next(ids)))


def test_line_repeats_same_type_only_every_30_minutes(digest):
    for _ in range(30):
        digest.add("DDoS")
        digest.tick(60)
    assert len(digest.line) == 1 and len(digest.mail) == 30
    digest.add("DDoS")
    digest.tick(60)
    assert len(digest.line) == 2
    assert "- DDoS: 30" in digest.line[1]          # รวมเหตุการณ์ที่เกิดระหว่างรอทั้งหมด


def test_line_reports_new_type_without_waiting(digest):
    digest.add("DDoS")
    digest.tick(60)
    digest.add("DDoS")
    digest.tick(60)
    digest.add("DoS Hulk")
    digest.tick(60)
    assert len(digest.line) == 2
    assert "- DoS Hulk: 1" in digest.line[1] and "- DDoS: 1" in digest.line[1]


def test_email_continues_after_line_cap(nids, digest, monkeypatch):
    monkeypatch.setattr(nids, "LINE_MAX_PER_DAY", 1)
    for kind in ("DDoS", "Bot", "DoS Hulk"):
        digest.add(kind)
        digest.tick(60)
    assert len(digest.line) == 1 and len(digest.mail) == 3


def test_line_error_is_retried_then_given_up(nids, digest, monkeypatch):
    calls = []
    monkeypatch.setattr(nids.requests, "post", lambda *a, **k: calls.append(1) or types.SimpleNamespace(status_code=500, text=""))
    digest.add("DDoS")
    for _ in range(6):
        digest.tick(60)
    assert len(calls) == nids.LINE_DIGEST_RETRIES
    assert nids._line_day["count"] == 0


def test_medium_unknown_goes_to_separate_email_only(digest):
    digest.unknown()
    digest.tick(600)
    assert digest.mail == []
    digest.unknown()
    digest.tick(300)
    assert digest.mail == ["[NIDS] พบพฤติกรรมน่าสงสัย ควรตรวจสอบ (2 เหตุการณ์)"]
    assert digest.line == []


@pytest.mark.parametrize("attack, detection, level, high, unknown", [
    ("DDoS", "Random Forest", "High", 1, 0), ("PortScan", "Random Forest", "Medium", 0, 0),
    ("Unknown Anomaly", "Isolation Forest", "Medium", 0, 1), ("Unknown Anomaly", "Isolation Forest", "High", 1, 0)])
def test_alert_routing(nids, client, monkeypatch, attack, detection, level, high, unknown):
    calls = {"high": 0, "unknown": 0}
    monkeypatch.setattr(nids, "digest_add", lambda *a: calls.update(high=calls["high"] + 1))
    monkeypatch.setattr(nids, "unknown_add", lambda *a: calls.update(unknown=calls["unknown"] + 1))
    monkeypatch.setattr(nids.detector, "predict_flow", lambda flow: {
        "attack_type": attack, "detection_type": detection, "risk_level": level, "risk_score": 60, "confidence": 0.6})
    assert client.post("/api/simulate_traffic").status_code == 200
    assert calls == {"high": high, "unknown": unknown}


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
