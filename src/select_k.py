"""
src/select_k.py -- เลือกจำนวนคุณลักษณะ (k) ของการทดลองหลักจาก Validation set

วิธีรัน (จากโฟลเดอร์หลัก):
    python -m src.select_k                 # ค่าเริ่มต้น --ks 20,40,76

ขั้นตอนของแต่ละ k (ฝึกบน Train เท่านั้น):
  1) จัดอันดับคุณลักษณะด้วย RF แบบเดียวกับ main_train.py แล้วเลือก k ตัวแรก
  2) SMOTE + RF หลายคลาส และ IF โดยเลือก contamination ใหม่ต่อ k ด้วยเกณฑ์เดิม (Hybrid FPR บน Validation ไม่เกินงบ)
  3) วัด F1 (Normal/Attack) ของ RF บน Validation และ Standard Error จาก bootstrap
เกณฑ์เลือก (one-standard-error rule): k ที่น้อยที่สุดซึ่ง F1 ต่ำกว่าค่าสูงสุดไม่เกิน 1 SE ของค่าสูงสุด
  ใช้ F1 ของ RF เพราะ FP ของ Hybrid ส่วนใหญ่มาจาก IF ซึ่งถูกคุมด้วยงบ FPR เดียวกันทุก k

บันทึกผลการเลือกก่อน แล้วจึงประเมินทุก k บน Test set เพื่อรายงานเปรียบเทียบ (ผล Test ไม่ถูกใช้ในการเลือก)
ไม่เขียนทับโมเดลที่ใช้งาน เขียนเฉพาะ models/k_selection_validation.csv, k_selection.json,
k_comparison_test.csv, k_comparison_test_per_class.csv และ feature_ranking.csv
"""
import argparse
import json
import os
import tempfile

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

from config import IF_FPR_BUDGET, MODEL_DIR, RF_PARAMS
from src.data_split import get_splits
from src.evaluation import compute_metrics, predict_systems
from src.feature_count_ablation import measure_latency, rank_features
from src.leakage_check import hash_rows
from src.resampling import apply_smote
from src.rf_decision import rf_decide
from src.train_if import train_if, tune_contamination

RULE = "smallest k whose validation RF F1 is within 1 bootstrap SE of the best k"


def bootstrap_f1_se(m, n_boot=2000, seed=42):
    """SE ของ F1 จากการสุ่มซ้ำ (bootstrap) ของ TP/FP/FN/TN บน Validation"""
    counts = np.array([m["TP"], m["FP"], m["FN"], m["TN"]], dtype="int64")
    n = int(counts.sum())
    tp, fp, fn, _tn = np.random.default_rng(seed).multinomial(n, counts / n, size=n_boot).T
    return float(np.std(2 * tp / np.maximum(2 * tp + fp + fn, 1), ddof=1))


def choose_k(rows):
    """rows: รายการ dict ที่มี k, RF_F1, RF_F1_SE -> (k ที่เลือก, k ที่ F1 สูงสุด, เกณฑ์ F1 ขั้นต่ำ)"""
    best = max(rows, key=lambda r: (r["RF_F1"], -r["k"]))
    floor = best["RF_F1"] - best["RF_F1_SE"]
    return min(r["k"] for r in rows if r["RF_F1"] >= floor), best["k"], floor


def prefixed(prefix, m):
    return {f"{prefix}_{name}": m[name] for name in ("Precision", "Recall", "F1", "FPR", "FN", "FP")}


def save_csv(df, name):
    df.to_csv(os.path.join(MODEL_DIR, name), index=False, encoding="utf-8-sig")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ks", default="20,40,76", help="ค่า k ที่เปรียบเทียบ คั่นด้วยจุลภาค")
    ap.add_argument("--latency-n", type=int, default=300, help="จำนวน flow ที่ใช้วัดเวลาต่อ flow")
    args = ap.parse_args()

    print("โหลดและแบ่งข้อมูลแบบเดียวกับ main_train.py ...")
    s = get_splits(check_saved=False)
    X_tr, y_tr, ym_tr = s["X_tr"], s["y_tr"], s["ym_tr"]
    y_val = s["y_val"].to_numpy().astype(int)
    imp = rank_features(X_tr, y_tr)
    save_csv(pd.DataFrame({"rank": range(1, len(imp) + 1), "feature": imp.index, "importance": imp.to_numpy()}),
             "feature_ranking.csv")
    ks = sorted({min(int(k), len(imp)) for k in args.ks.split(",") if k.strip()})

    rows, fitted = [], {}
    for k in ks:
        print(f"\n=== k = {k}: ฝึกบน Train และประเมินบน Validation ===")
        feats = imp.index[:k].tolist()
        X_bal, y_bal = apply_smote(X_tr[feats], ym_tr)
        rf = RandomForestClassifier(**RF_PARAMS).fit(X_bal, y_bal)
        del X_bal, y_bal
        X_normal = X_tr.loc[y_tr.to_numpy() == 0, feats]
        X_val = s["X_val"][feats]
        c, _table = tune_contamination(X_normal, X_val, rf_decide(rf, X_val)[0], y_val, save=False)
        iforest = train_if(X_normal, contamination=c, save=False)
        rf_pred, _t, _i, hybrid_pred = predict_systems(rf, iforest, X_val)
        m_rf, m_hy = compute_metrics(y_val, rf_pred), compute_metrics(y_val, hybrid_pred)
        rows.append({"k": k, "contamination": c, "RF_F1_SE": bootstrap_f1_se(m_rf),
                     **prefixed("RF", m_rf), **prefixed("Hybrid", m_hy)})
        fitted[k] = (feats, rf, iforest, c)
        print(f"  contamination={c} | RF F1={m_rf['F1']:.5f} (SE {rows[-1]['RF_F1_SE']:.5f}) | "
              f"Hybrid F1={m_hy['F1']:.5f} FPR={m_hy['FPR']:.4f}")

    chosen, best_k, floor = choose_k(rows)
    val = pd.DataFrame(rows)
    val["Within_1SE"] = val["RF_F1"] >= floor
    val["Chosen"] = val["k"] == chosen
    save_csv(val, "k_selection_validation.csv")
    with open(os.path.join(MODEL_DIR, "k_selection.json"), "w", encoding="utf-8") as f:
        json.dump({"chosen_k": chosen, "best_f1_k": best_k, "f1_floor": floor, "candidates": ks, "rule": RULE,
                   "selected_on": "validation", "if_fpr_budget": IF_FPR_BUDGET,
                   "contamination": fitted[chosen][3]}, f, ensure_ascii=False, indent=2)
    print("\n" + val.round(5).to_string(index=False))
    print(f"\n✅ เลือก k = {chosen} จาก Validation (F1 สูงสุดที่ k = {best_k}, ต้องไม่ต่ำกว่า {floor:.5f})")

    print("\n=== ประเมินทุก k บน Test set (รายงานเปรียบเทียบเท่านั้น) ===")
    y_te, ym_te = s["y_te"].to_numpy().astype(int), s["ym_te"].to_numpy()
    test_rows, per_class = [], []
    for k, (feats, rf, iforest, c) in fitted.items():
        X_te = s["X_te"][feats]
        rf_pred, _t, _i, hybrid_pred = predict_systems(rf, iforest, X_te)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "rf.pkl")
            joblib.dump(rf, path)
            size_mb = os.path.getsize(path) / 1e6
        has_copy = np.isin(hash_rows(X_te, feats), hash_rows(X_tr[feats], feats))
        lat_mean, lat_median, lat_p95 = measure_latency(rf, iforest, X_te, args.latency_n)
        test_rows.append({"k": k, "contamination": c,
                          **prefixed("RF", compute_metrics(y_te, rf_pred)),
                          **prefixed("Hybrid", compute_metrics(y_te, hybrid_pred)),
                          "Test_rows_with_train_copy_%": float(has_copy.mean() * 100),
                          "Latency_mean_ms": lat_mean, "Latency_median_ms": lat_median, "Latency_p95_ms": lat_p95,
                          "RF_size_MB": size_mb})
        hits = pd.DataFrame({"Class": ym_te, "RF_Recall": rf_pred, "Hybrid_Recall": hybrid_pred})[y_te == 1]
        g = hits.groupby("Class").agg(n_test=("RF_Recall", "size"), RF_Recall=("RF_Recall", "mean"),
                                      Hybrid_Recall=("Hybrid_Recall", "mean")).reset_index()
        g.insert(0, "k", k)
        per_class.append(g)
    test = pd.DataFrame(test_rows)
    save_csv(test, "k_comparison_test.csv")
    save_csv(pd.concat(per_class), "k_comparison_test_per_class.csv")
    print(test.round(5).to_string(index=False))


if __name__ == "__main__":
    main()
