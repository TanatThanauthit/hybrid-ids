"""
src/feature_count_ablation.py -- ทดลอง ablation ตามจำนวนคุณลักษณะ (เช่น 20 / 40 / 76) เพื่อวัดต้นทุนของการลดคุณลักษณะ

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.feature_count_ablation                      # ค่าเริ่มต้น --ks 20,40,76
    python -m src.feature_count_ablation --ks 20,76 --latency-n 200

ทำอะไร (แต่ละจำนวนคุณลักษณะ k):
  1) เลือกคุณลักษณะ k ตัว: เริ่มจาก 20 ตัวที่ใช้งานจริง (selected_features.pkl) แล้วเติมตัวถัดไปตามความสำคัญ
     (จัดอันดับจาก RF ที่ฝึกบนชุดฝึกเท่านั้น) ชุดที่ใหญ่กว่าจึงครอบชุดที่เล็กกว่าเสมอ
  2) ใช้ SMOTE เฉพาะชุดฝึก แล้วฝึก RF แบบ multi-class ด้วยพารามิเตอร์จาก config.RF_PARAMS
  3) ฝึก IF บนรายการปกติของชุดฝึก ด้วยค่า contamination เดิมที่ใช้งานจริง (ไม่ปรับจูนใหม่)
  4) ประเมินบนชุดทดสอบชุดเดียวกับในรายงาน: RF และระบบผสม (RF -> IF)
  5) วัดเวลาประมวลผลต่อ flow (แบบทีละ flow เหมือน hybrid_engine), ขนาดไฟล์ RF, และสัดส่วนแถว Test
     ที่มีสำเนาเหมือนกันทุกคุณลักษณะในชุดฝึก

ความปลอดภัย: สคริปต์นี้ไม่เรียก train_rf / train_if / tune_contamination / select_features_rf ของ src
และไม่เขียนทับ rf_model.pkl, if_model.pkl, selected_features.pkl หรือ if_contamination.json
เขียนผลเฉพาะ models/feature_count_ablation.csv และ models/feature_count_ablation_per_class.csv
(ไฟล์โมเดลที่ใช้เวลาวัดขนาดถูกเขียนในโฟลเดอร์ชั่วคราวแล้วลบทิ้ง)

หมายเหตุ: ใช้เวลานาน (ฝึก RF บนข้อมูลหลังทำ SMOTE ต่อ 1 ค่า k) ควรรันขณะไม่ใช้เครื่องทำงานอื่น
และเวลาประมวลผลต่อ flow ขึ้นกับเครื่อง จึงใช้เปรียบเทียบระหว่างค่า k ในการรันครั้งเดียวกันเท่านั้น
"""
import argparse
import json
import os
import tempfile
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier

import config
from config import MODEL_DIR
from src.leakage_check import bin_metrics, hash_rows, pct
from src.data_split import get_splits
from src.resampling import apply_smote
from src.rf_decision import rf_decide

RF_PARAMS = dict(getattr(config, "RF_PARAMS", {"n_estimators": 100, "random_state": 42, "n_jobs": -1}))
IF_PARAMS = dict(getattr(config, "IF_PARAMS", {"n_estimators": 100, "random_state": 42, "n_jobs": -1}))


def regenerate_split():
    """ขั้นตอนเดียวกับ main_train.py ผ่าน src.data_split.get_splits (แหล่งเดียวของตรรกะ split)
    คืน (X_tr, y_tr, ym_tr, X_te, y_te, ym_te) ทุกฟีเจอร์ก่อนคัดเลือก"""
    s = get_splits(check_saved=False)
    return s["X_tr"], s["y_tr"], s["ym_tr"], s["X_te"], s["y_te"], s["ym_te"]


def rank_features(X_tr, y_tr):
    rf = RandomForestClassifier(n_estimators=RF_PARAMS.get("n_estimators", 100), random_state=42, n_jobs=-1)
    rf.fit(X_tr, y_tr)
    return pd.Series(rf.feature_importances_, index=X_tr.columns).sort_values(ascending=False)


def build_set(k, saved, imp):
    if k >= len(imp):
        return list(imp.index)
    if k <= len(saved):
        return [f for f in imp.index if f in saved][:k]
    rest = [f for f in imp.index if f not in saved]
    return list(saved) + rest[: k - len(saved)]


def measure_latency(rf, iforest, X_te_k, n):
    """เวลาประมวลผลต่อ flow (ms) แบบเดียวกับ hybrid_engine: DataFrame 1 แถว -> RF -> (ถ้า Normal) IF"""
    rf.n_jobs = 1
    iforest.n_jobs = 1
    feats = list(X_te_k.columns)
    idx = np.random.RandomState(0).choice(len(X_te_k), size=min(n, len(X_te_k)), replace=False)
    rows = X_te_k.iloc[idx].to_numpy()
    times = []
    for i, r in enumerate(list(rows[:20]) + list(rows)):    # 20 รอบแรกเป็น warm-up ไม่นับ
        t0 = time.perf_counter()
        X = pd.DataFrame([r], columns=feats)
        is_attack, _t, _p = rf_decide(rf, X)
        if int(is_attack[0]) == 0:
            iforest.score_samples(X)
        if i >= 20:
            times.append((time.perf_counter() - t0) * 1000)
    rf.n_jobs = -1
    iforest.n_jobs = -1
    t = np.asarray(times)
    return float(t.mean()), float(np.median(t)), float(np.percentile(t, 95))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ks", default="20,40,76", help="จำนวนคุณลักษณะที่ต้องการทดลอง คั่นด้วยจุลภาค")
    ap.add_argument("--latency-n", type=int, default=300, help="จำนวน flow ที่ใช้วัดเวลาต่อ flow")
    args = ap.parse_args()
    ks = sorted({int(x) for x in args.ks.split(",") if x.strip()})
    t_all = time.time()

    saved = list(joblib.load(os.path.join(MODEL_DIR, "selected_features.pkl")))
    split = joblib.load(os.path.join(MODEL_DIR, "test_split.pkl"))
    c_path = os.path.join(MODEL_DIR, "if_contamination.json")
    with open(c_path, encoding="utf-8") as f:
        contamination = float(json.load(f)["contamination"])
    print(f"contamination ของ IF ที่ใช้งานจริง = {contamination} (ใช้ค่านี้กับทุก k ไม่ปรับจูนใหม่)")

    print("โหลดและ split ซ้ำ (ใช้เวลาสักพัก) ...")
    X_tr, y_tr, ym_tr, X_te, y_te, ym_te = regenerate_split()
    same = (X_te.index.equals(split["X"].index)
            and bool(np.allclose(X_te[saved].iloc[:1000].to_numpy(dtype="float64"),
                                 split["X"][saved].iloc[:1000].to_numpy(dtype="float64"),
                                 rtol=1e-9, atol=0.0, equal_nan=True)))
    if not same:
        print("⚠️ split ที่สร้างซ้ำไม่ตรงกับ test_split.pkl — หยุดการทดลอง (ผลจะเทียบกับรายงานไม่ได้)")
        return
    print("✅ split ตรงกับ test_split.pkl")
    y_true = y_te.to_numpy().astype(int)
    ym = ym_te.to_numpy()

    print("จัดอันดับความสำคัญของคุณลักษณะจากชุดฝึก ...")
    imp = rank_features(X_tr, y_tr)
    overlap = len(set(imp.index[:len(saved)]) & set(saved))
    print(f"  top-{len(saved)} ของการจัดอันดับซ้ำตรงกับ selected_features.pkl {overlap}/{len(saved)} ตัว")

    rows, per_class = [], []
    for k in ks:
        feats = build_set(k, saved, imp)
        k_real = len(feats)
        print(f"\n=== k = {k_real} คุณลักษณะ ===")
        Xtr_k, Xte_k = X_tr[feats], X_te[feats]

        t0 = time.time()
        X_bal, y_bal = apply_smote(Xtr_k, ym_tr)
        rf = RandomForestClassifier(**RF_PARAMS).fit(X_bal, y_bal)
        t_rf = time.time() - t0
        del X_bal, y_bal

        iforest = IsolationForest(**{**IF_PARAMS, "contamination": contamination}).fit(Xtr_k[y_tr.to_numpy() == 0])

        rf_pred = np.asarray(rf_decide(rf, Xte_k)[0]).astype(int)
        if_anom = (iforest.predict(Xte_k) == -1).astype(int)
        hy_pred = ((rf_pred == 1) | (if_anom == 1)).astype(int)
        m_rf, m_hy = bin_metrics(y_true, rf_pred), bin_metrics(y_true, hy_pred)

        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "rf.pkl")
            joblib.dump(rf, p)
            size_mb = os.path.getsize(p) / 1e6
        lat_mean, lat_med, lat_p95 = measure_latency(rf, iforest, Xte_k, args.latency_n)

        h_tr, h_te = hash_rows(Xtr_k, feats), hash_rows(Xte_k, feats)
        has_copy = np.isin(h_te, h_tr)
        err = rf_pred != y_true
        rows.append({
            "k": k_real,
            "RF_Recall": m_rf["recall"], "RF_FPR": m_rf["fpr"], "RF_Precision": m_rf["precision"],
            "RF_F1": 2 * m_rf["precision"] * m_rf["recall"] / (m_rf["precision"] + m_rf["recall"]),
            "RF_FN": m_rf["FN"], "RF_FP": m_rf["FP"],
            "Hybrid_Recall": m_hy["recall"], "Hybrid_FPR": m_hy["fpr"], "Hybrid_Precision": m_hy["precision"],
            "Hybrid_F1": 2 * m_hy["precision"] * m_hy["recall"] / (m_hy["precision"] + m_hy["recall"]),
            "Test_rows_with_train_copy_%": float(has_copy.mean() * 100),
            "RF_errors_on_copy_rows_%": float(err[has_copy].sum() / err.sum() * 100) if err.sum() else np.nan,
            "Latency_mean_ms": lat_mean, "Latency_median_ms": lat_med, "Latency_p95_ms": lat_p95,
            "RF_size_MB": size_mb, "Train_RF_sec": t_rf,
        })
        s = pd.DataFrame({"label": ym, "hit": rf_pred})
        s = s[s["label"] != "BENIGN"].groupby("label")["hit"].agg(["size", "mean"])
        for lab, r in s.iterrows():
            per_class.append({"k": k_real, "Class": lab, "n_test": int(r["size"]), "RF_Recall": float(r["mean"])})
        print(f"  RF: Recall={pct(m_rf['recall'])} FPR={pct(m_rf['fpr'])} | Hybrid: Recall={pct(m_hy['recall'])} FPR={pct(m_hy['fpr'])}")
        print(f"  เวลา/flow: เฉลี่ย {lat_mean:.2f} ms, p95 {lat_p95:.2f} ms | ขนาด RF {size_mb:,.0f} MB | ฝึก RF {t_rf / 60:.1f} นาที")
        del rf, iforest

    tab = pd.DataFrame(rows)
    pc = pd.DataFrame(per_class).pivot(index="Class", columns="k", values="RF_Recall")
    n_test = pd.DataFrame(per_class).drop_duplicates("Class").set_index("Class")["n_test"]
    pc.insert(0, "n_test", n_test)

    pd.set_option("display.width", 250)
    print("\n" + tab.round(4).to_string(index=False))
    print("\nRF Recall รายคลาสโจมตี (คอลัมน์ = จำนวนคุณลักษณะ):")
    print(pc.round(4).to_string())

    # ตรวจความสอดคล้องกับผลที่ใช้งานจริง (ถ้า k ที่เท่ากับ 20 อยู่ในการทดลอง)
    tm_path = os.path.join(MODEL_DIR, "test_metrics.json")
    if len(saved) in tab["k"].values and os.path.exists(tm_path):
        with open(tm_path, encoding="utf-8") as f:
            ref = json.load(f)["Random Forest"]
        mine = tab[tab["k"] == len(saved)].iloc[0]
        print(f"\nตรวจความสอดคล้อง k={len(saved)} กับโมเดลที่ใช้งานจริง: "
              f"Recall {mine['RF_Recall'] * 100:.2f}% (จริง {ref['Recall'] * 100:.2f}%) | "
              f"FPR {mine['RF_FPR'] * 100:.2f}% (จริง {ref['FPR'] * 100:.2f}%)")
        print("  ถ้าต่างกันมาก แสดงว่าพารามิเตอร์ RF ใน config.RF_PARAMS ต่างจากที่ train_rf ใช้ ให้ระวังเมื่อเทียบกับรายงาน")

    tab.to_csv(os.path.join(MODEL_DIR, "feature_count_ablation.csv"), index=False, encoding="utf-8-sig")
    pc.to_csv(os.path.join(MODEL_DIR, "feature_count_ablation_per_class.csv"), encoding="utf-8-sig")
    print(f"\n✅ บันทึก feature_count_ablation.csv และ feature_count_ablation_per_class.csv ที่ {MODEL_DIR}"
          f" (ใช้เวลารวม {(time.time() - t_all) / 60:.1f} นาที)")


if __name__ == "__main__":
    main()
