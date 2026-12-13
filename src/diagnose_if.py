"""
src/diagnose_if.py -- วินิจฉัย Isolation Forest หลายรูปแบบ (ขนาดตัวอย่าง/จำนวนต้นไม้) ด้วย AUC

วิธีรัน (จากโฟลเดอร์หลัก):
    python -m src.diagnose_if

หลักการ (แก้จากฉบับเดิมที่ฝึก IF บน Test set แล้วเลือกรูปแบบจาก Test เดิม ซึ่งทำให้ผลดูดีเกินจริง):
  - ฝึก IF เฉพาะ Normal ใน "Train" (ฟีเจอร์ที่เลือกแล้ว ไม่รวมข้อมูลสังเคราะห์จาก SMOTE)
  - เลือกรูปแบบที่ดีที่สุดจาก AUC บน "Validation"
  - รายงาน AUC บน "Test" ของทุกรูปแบบ และ AUC แยกตามชนิดโจมตีของรูปแบบที่เลือก (ไม่ใช้ Test เลือกรูปแบบ)
อ่านอย่างเดียว: ไม่ทับ if_model.pkl เขียนเฉพาะ models/if_diagnosis.csv และ models/if_diagnosis_per_class.csv
"""
import os
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score

from config import MODEL_DIR, IF_PARAMS
from src.data_split import get_splits

CONFIGS = [
    ("Top-20, max_samples=auto", {}),
    ("Top-20, max_samples=2048", {"max_samples": 2048}),
    ("Top-20, n_estimators=500", {"n_estimators": 500}),
    ("Top-20, max_samples=2048, n_estimators=500", {"max_samples": 2048, "n_estimators": 500}),
]


def load_data():
    """Train (เฉพาะ Normal) / Validation / Test ด้วยฟีเจอร์ที่เลือก จาก src.data_split.get_splits"""
    features_path = os.path.join(MODEL_DIR, "selected_features.pkl")
    if not os.path.exists(features_path):
        print("❌ ไม่พบ selected_features.pkl — กรุณารัน main_train.py ก่อน")
        return None
    print("⏳ กำลังโหลดและแบ่งข้อมูล (ขั้นตอนเดียวกับ main_train.py)...")
    s = get_splits(check_saved=True)
    sel = list(joblib.load(features_path))
    return {
        "features": sel,
        "X_tr_normal": s["X_tr"][sel][s["y_tr"].to_numpy() == 0],
        "X_val": s["X_val"][sel], "y_val": s["y_val"].to_numpy(),
        "X_te": s["X_te"][sel], "y_te": s["y_te"].to_numpy(), "ym_te": s["ym_te"].to_numpy(),
    }


def diagnose_if(data):
    print("\n" + "=" * 80)
    print("🔍 การวินิจฉัย Isolation Forest (ฝึกบน Train, เลือกบน Validation, รายงานบน Test)")
    print("=" * 80)

    results, models = [], {}
    for i, (name, extra) in enumerate(CONFIGS, 1):
        print(f"\n[{i}] {name}")
        model = IsolationForest(**{**IF_PARAMS, **extra}).fit(data["X_tr_normal"])
        auc_val = roc_auc_score(data["y_val"], -model.score_samples(data["X_val"]))
        auc_te = roc_auc_score(data["y_te"], -model.score_samples(data["X_te"]))
        print(f"  AUC Validation = {auc_val:.4f} | AUC Test = {auc_te:.4f}")
        results.append({"config": name, "auc_val": auc_val, "auc_test": auc_te})
        models[name] = model

    best = max(results, key=lambda r: r["auc_val"])   # เลือกจาก Validation เท่านั้น
    print(f"\n🏆 รูปแบบที่ดีที่สุดบน Validation: {best['config']} (AUC val = {best['auc_val']:.4f}, test = {best['auc_test']:.4f})")

    print("\n" + "=" * 80)
    print("📊 AUC บน Test ของรูปแบบที่เลือก แยกตามชนิดโจมตี (Normal เทียบกับชนิดนั้น)")
    print("=" * 80)
    scores = -models[best["config"]].score_samples(data["X_te"])
    ym = data["ym_te"]
    normal = ym == "BENIGN"
    per_class = []
    for attack in sorted(set(ym) - {"BENIGN"}):
        m = ym == attack
        if not m.any():
            continue
        y_bin = np.concatenate([np.zeros(int(normal.sum())), np.ones(int(m.sum()))])
        auc = roc_auc_score(y_bin, np.concatenate([scores[normal], scores[m]]))
        per_class.append({"attack": attack, "n_samples": int(m.sum()), "auc": auc})
        print(f"  {attack:28s} | n={int(m.sum()):7,} | AUC = {auc:.4f}")

    df_results = pd.DataFrame(results)
    df_results["selected_by_validation"] = df_results["config"] == best["config"]
    df_per_class = pd.DataFrame(per_class)
    df_results.to_csv(os.path.join(MODEL_DIR, "if_diagnosis.csv"), index=False)
    df_per_class.to_csv(os.path.join(MODEL_DIR, "if_diagnosis_per_class.csv"), index=False)
    print(f"\n✅ บันทึก if_diagnosis.csv และ if_diagnosis_per_class.csv ที่ {MODEL_DIR}")
    return df_results, df_per_class


if __name__ == "__main__":
    data = load_data()
    if data is None:
        sys.exit(1)
    print(f"Train Normal: {len(data['X_tr_normal']):,} | Validation: {len(data['X_val']):,} | Test: {len(data['X_te']):,} | ฟีเจอร์: {len(data['features'])}")
    df_results, df_per_class = diagnose_if(data)
    print("\n" + "=" * 80)
    print("📋 สรุปผลการวินิจฉัย")
    print("=" * 80)
    print(df_results.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
