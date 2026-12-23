"""เตรียมระบบจำลองก่อน import app: โมเดลเล็กและฐานข้อมูลอยู่ในโฟลเดอร์ชั่วคราว ไม่ใช้ค่าจาก .env จริง"""
import os
import shutil
import tempfile

import joblib
import numpy as np
import pandas as pd
import pytest

TMP = tempfile.mkdtemp(prefix="nids_test_")
ADMIN_PASSWORD = "test-password-123"
# app.py ไม่ทับตัวแปรที่มีอยู่แล้ว การตั้งค่าว่างจึงกันไม่ให้โทเคนจริงใน .env ถูกใช้
os.environ.update({
    "NIDS_DB_PATH": os.path.join(TMP, "test.db"), "NIDS_ADMIN_PASSWORD": ADMIN_PASSWORD,
    "FLASK_SECRET_KEY": "x" * 40, "ALERT_DIGEST_SEC": "3600", "APP_BASE_URL": "",
    "LINE_CHANNEL_ACCESS_TOKEN": "", "LINE_USER_ID": "", "LINE_MAX_PER_DAY": "10", "LINE_COOLDOWN_SEC": "60",
    "SMTP_USER": "", "SMTP_PASSWORD": "", "EMAIL_FROM": "", "EMAIL_TO": "",
    "SESSION_COOKIE_SECURE": "0",
})

import config  # noqa: E402

config.MODEL_DIR = os.path.join(TMP, "models")
os.makedirs(config.MODEL_DIR)


def _build_models():
    from sklearn.ensemble import IsolationForest, RandomForestClassifier
    rng = np.random.default_rng(0)
    cols = ["f1", "f2", "f3"]
    centers = {"BENIGN": 0, "DDoS": 20, "PortScan": -20}
    X = pd.DataFrame(np.vstack([rng.normal(c, 1, (200, 3)) for c in centers.values()]), columns=cols)
    y = pd.Series(np.repeat(list(centers), 200))
    joblib.dump(RandomForestClassifier(20, random_state=0).fit(X, y), os.path.join(config.MODEL_DIR, "rf_model.pkl"))
    joblib.dump(IsolationForest(n_estimators=50, contamination=0.01, random_state=0).fit(X[y == "BENIGN"]),
                os.path.join(config.MODEL_DIR, "if_model.pkl"))
    joblib.dump({"X": X, "y_bin": (y != "BENIGN").astype(int), "y_multi": y},
                os.path.join(config.MODEL_DIR, "test_split.pkl"))


_build_models()


@pytest.fixture(scope="session")
def nids():
    import app
    yield app
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import requests

    def blocked(*args, **kwargs):
        raise AssertionError("ชุดทดสอบห้ามเรียกเครือข่าย")
    monkeypatch.setattr(requests, "post", blocked)


@pytest.fixture
def client(nids):
    c = nids.app.test_client()
    r = c.post("/login", json={"email": "admin@nids.local", "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.get_json()
    return c
