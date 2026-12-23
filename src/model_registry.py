import sqlite3
import time
from config import DB_PATH


def register_models(entries, db_path=None, when=None):
    """
    บันทึกผลการประเมินของโมเดลลงตาราง models (โครงสร้างเดียวกับ app.py)
    entries: list ของ dict {model_name, model_type, accuracy, precision, recall, f1}
    แถวสุดท้ายที่ใส่จะเป็น "โมเดลล่าสุด" ที่ app.py อ้างอิง (get_latest_model_id) — ให้ใส่ Hybrid เป็นแถวสุดท้าย
    when: เวลาที่ฝึกโมเดล (epoch วินาที) ; ไม่ระบุ = เวลาปัจจุบัน
    Returns: (list ของ model_id, db_path)
    """
    path = db_path or DB_PATH
    conn = sqlite3.connect(path, timeout=10.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute('''
            CREATE TABLE IF NOT EXISTS models (
                model_id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER,
                model_name TEXT NOT NULL,
                model_type TEXT NOT NULL,
                accuracy REAL,
                precision_score REAL,
                recall_score REAL,
                f1_score REAL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (admin_id) REFERENCES admins (admin_id)
            )
        ''')
        created_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(when))
        ids = []
        for e in entries:
            cur = conn.execute('''
                INSERT INTO models (admin_id, model_name, model_type, accuracy,
                    precision_score, recall_score, f1_score, created_at)
                VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)
            ''', (e["model_name"], e["model_type"], float(e["accuracy"]), float(e["precision"]),
                  float(e["recall"]), float(e["f1"]), created_at))
            ids.append(cur.lastrowid)
        conn.commit()
        return ids, path
    finally:
        conn.close()


def register_evaluation(test_metrics, db_path=None, when=None):
    """
    ลงทะเบียนผลประเมินบน Test set ของ RF / IF / Hybrid ลงตาราง models (Hybrid เป็นแถวสุดท้าย = โมเดลล่าสุด)
    test_metrics: dict {"Random Forest": m, "Isolation Forest": m, "Hybrid (RF -> IF)": m}
    โดย m มีคีย์ Accuracy, Precision, Recall, F1 (ผลจาก src.evaluation.compute_metrics)
    """
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(when))
    names = {"Random Forest": ("rf", "Random Forest (multi-class)"),
             "Isolation Forest": ("if", "Isolation Forest"),
             "Hybrid (RF -> IF)": ("hybrid", "Hybrid (RF -> IF)")}
    entries = [{"model_name": f"{names[n][0]}-{stamp}", "model_type": names[n][1],
                "accuracy": m["Accuracy"], "precision": m["Precision"],
                "recall": m["Recall"], "f1": m["F1"]} for n, m in test_metrics.items()]
    return register_models(entries, db_path, when)
