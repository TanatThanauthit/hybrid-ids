"""
src/leakage_check.py -- ตรวจ (1) การกระจายของ confidence ที่หน้าเว็บแสดง 100.0%  และ (2) สัญญาณ data leakage

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.leakage_check                 # ตรวจครบ (ต้องโหลด CICIDS2017 + split ใหม่ ใช้เวลาระดับเดียวกับ main_train ขั้นที่ 1-2)
    python -m src.leakage_check --skip-train    # ตรวจเฉพาะข้อ 1 และ 3 (ไม่ต้องโหลด CSV; เร็ว)

สคริปต์นี้อ่านอย่างเดียว: ไม่เทรนใหม่ ไม่แก้โมเดล/ฐานข้อมูล และเขียนผลลงไฟล์เดียวคือ models/leakage_check.json

ตรวจอะไรบ้าง
  [1] Confidence บน Test set: สัดส่วนที่แสดงเป็น 100.0% จริง, สัดส่วนที่เท่ากับ 1.0 พอดี,
      และข้อผิดพลาด (FN/FP) ที่ RF มั่นใจเกือบ 100% (over-confident)
  [2] แถวซ้ำ (exact duplicate บน 20 ฟีเจอร์) ระหว่าง Train กับ Test และผลลัพธ์แยกตามกลุ่ม "ซ้ำ" / "ใหม่จริง"
      + เปรียบเทียบ Train (in-sample) กับ Test
  [3] ความสามารถในการแยกคลาสของแต่ละฟีเจอร์เดี่ยวๆ (AUC) เพื่อหาฟีเจอร์ที่ "เฉลยคำตอบ"
"""
import argparse
import json
import os
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from config import MODEL_DIR
from src.rf_decision import rf_decide

# ค่า confidence ที่หน้าเว็บปัดเป็น "100.0%" (แสดง 1 ตำแหน่งทศนิยม)
DISPLAY_CUTOFF = 0.9995
EXACT_ONE = 1.0 - 1e-12


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------

def bin_metrics(y_true, y_pred):
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())

    def ratio(a, b):
        return float(a / b) if b else None

    return {
        "n": int(len(y_true)), "TP": tp, "FP": fp, "TN": tn, "FN": fn,
        "accuracy": ratio(tp + tn, len(y_true)),
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "fpr": ratio(fp, fp + tn),
    }


def rf_scores(rf, X):
    """คืน (pred 0/1, p_attack) ด้วย rf_decide ตัวเดียวกับที่ hybrid_engine ใช้"""
    is_attack, _types, p_attack = rf_decide(rf, X)
    return np.asarray(is_attack).astype(int), np.asarray(p_attack, dtype="float64")


def confidence_report(y_true, pred, p_attack):
    """confidence ที่หน้าเว็บแสดง: Known = P(attack), Normal = 1 - P(attack)
    (flow ที่ IF ตีเป็น Unknown แสดงเป็น anomaly score จึงไม่รวมในที่นี้)"""
    y_true = np.asarray(y_true).astype(int)
    conf = np.where(pred == 1, p_attack, 1.0 - p_attack)
    out = {
        "n": int(len(conf)),
        "share_displayed_100pct": float((conf >= DISPLAY_CUTOFF).mean()),
        "share_exactly_1": float((conf >= EXACT_ONE).mean()),
        "quantiles": {f"q{int(q * 100):02d}": float(np.quantile(conf, q)) for q in (0.01, 0.05, 0.25, 0.5)},
    }
    for name, mask in (("predicted_normal", pred == 0), ("predicted_attack", pred == 1)):
        out[name] = {
            "n": int(mask.sum()),
            "share_displayed_100pct": float((conf[mask] >= DISPLAY_CUTOFF).mean()) if mask.any() else None,
        }
    fn = (y_true == 1) & (pred == 0)   # โจมตีแต่ RF บอกปกติ
    fp = (y_true == 0) & (pred == 1)   # ปกติแต่ RF บอกโจมตี
    out["errors"] = {
        "FN_count": int(fn.sum()),
        "FN_with_displayed_100pct": int((conf[fn] >= DISPLAY_CUTOFF).sum()),
        "FP_count": int(fp.sum()),
        "FP_with_displayed_100pct": int((conf[fp] >= DISPLAY_CUTOFF).sum()),
    }
    return out


def hash_rows(df, features):
    return pd.util.hash_pandas_object(df[features], index=False).to_numpy()


def regenerate_split():
    """สร้าง split ซ้ำด้วยขั้นตอนเดียวกับ main_train.py ผ่าน src.data_split.get_splits (แหล่งเดียวของตรรกะ split)
    คืน (X_tr, y_tr, ym_tr, X_te, y_te) ทุกฟีเจอร์ก่อนคัดเลือก
    check_saved=False: ให้แต่ละสคริปต์ตรวจเทียบกับ test_split.pkl เองตามที่เคยทำ (รายงานเตือนแล้วหยุดอย่างนุ่มนวล)"""
    from src.data_split import get_splits

    s = get_splits(check_saved=False)
    return s["X_tr"], s["y_tr"], s["ym_tr"], s["X_te"], s["y_te"]


def pct(v):
    return "n/a" if v is None else f"{v * 100:.2f}%"


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-train", action="store_true", help="ข้ามการตรวจที่ต้องใช้ Train set (ไม่โหลด CSV)")
    ap.add_argument("--sample-train", type=int, default=100000, help="จำนวนแถว Train ที่สุ่มมาวัด in-sample")
    args = ap.parse_args()
    t0 = time.time()
    report = {}

    print("โหลดโมเดลและ test_split.pkl ...")
    rf = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    rf.n_jobs = -1
    split = joblib.load(os.path.join(MODEL_DIR, "test_split.pkl"))
    X_te, y_te, ym_te = split["X"], split["y_bin"].to_numpy(), split["y_multi"]
    features = list(rf.feature_names_in_)
    X_te = X_te[features]
    print(f"Test: {len(X_te):,} แถว | ฟีเจอร์: {len(features)}")

    # ---------------- [1] confidence บน Test ----------------
    print("\n[1] การกระจายของ confidence บน Test set")
    pred_te, p_te = rf_scores(rf, X_te)
    report["test_metrics_rf"] = bin_metrics(y_te, pred_te)
    report["test_confidence"] = confidence_report(y_te, pred_te, p_te)
    c = report["test_confidence"]
    print(f"  RF Test: Recall={pct(report['test_metrics_rf']['recall'])}  FPR={pct(report['test_metrics_rf']['fpr'])}")
    print(f"  สัดส่วนที่หน้าเว็บแสดง 100.0%: ทั้งหมด {pct(c['share_displayed_100pct'])} | "
          f"Normal {pct(c['predicted_normal']['share_displayed_100pct'])} | "
          f"Attack {pct(c['predicted_attack']['share_displayed_100pct'])}")
    print(f"  สัดส่วนที่เท่ากับ 1.0 พอดี: {pct(c['share_exactly_1'])}")
    print(f"  ควอนไทล์ confidence: {c['quantiles']}")
    e = c["errors"]
    print(f"  ข้อผิดพลาดที่ RF มั่นใจ ≥99.95%: FN {e['FN_with_displayed_100pct']:,}/{e['FN_count']:,} | "
          f"FP {e['FP_with_displayed_100pct']:,}/{e['FP_count']:,}")

    # ---------------- [3] single-feature AUC ----------------
    print("\n[3] ความสามารถแยกคลาส (Attack vs Normal) ของฟีเจอร์เดี่ยวๆ บน Test (AUC; 0.5 = สุ่ม)")
    imp = dict(zip(rf.feature_names_in_, rf.feature_importances_))
    rows = []
    for f in features:
        auc = roc_auc_score(y_te, X_te[f].to_numpy(dtype="float64"))
        rows.append({"feature": f, "auc": float(max(auc, 1 - auc)), "rf_importance": float(imp[f])})
    rows.sort(key=lambda r: -r["auc"])
    report["single_feature_auc"] = rows
    for r in rows[:8]:
        print(f"  {r['feature']:<30} AUC={r['auc']:.4f}  importance={r['rf_importance']:.4f}")

    # ---------------- [2] duplicates / in-sample ----------------
    if args.skip_train:
        print("\n[2] ข้าม (ใช้ --skip-train)")
    else:
        print("\n[2] โหลดและ split ซ้ำเพื่อตรวจแถวซ้ำระหว่าง Train/Test (ใช้เวลาสักพัก) ...")
        X_tr, y_tr, ym_tr, X_te2, _y_te2 = regenerate_split()
        same = (X_te2.index.equals(split["X"].index)
                and bool(np.allclose(X_te2[features].iloc[:1000].to_numpy(dtype="float64"),
                                     split["X"][features].iloc[:1000].to_numpy(dtype="float64"),
                                     rtol=1e-9, atol=0.0, equal_nan=True)))
        report["split_matches_saved_test"] = bool(same)
        if not same:
            print("  ⚠️ split ที่สร้างซ้ำไม่ตรงกับ test_split.pkl (ข้อมูลหรือขั้นตอน clean ต่างจากตอนเทรน) — ข้ามข้อ [2]")
        else:
            print("  ✅ split ตรงกับ test_split.pkl")
            h_tr = hash_rows(X_tr, features)
            h_te = hash_rows(X_te, features)
            dup_in_test = np.isin(h_te, h_tr)
            report["duplicates"] = {
                "train_rows": int(len(h_tr)),
                "within_train_dup_share": float(pd.Series(h_tr).duplicated().mean()),
                "within_test_dup_share": float(pd.Series(h_te).duplicated().mean()),
                "test_rows_with_exact_copy_in_train": int(dup_in_test.sum()),
                "test_rows_with_exact_copy_in_train_share": float(dup_in_test.mean()),
            }
            d = report["duplicates"]
            print(f"  แถวซ้ำภายใน Train {pct(d['within_train_dup_share'])} | ภายใน Test {pct(d['within_test_dup_share'])}")
            print(f"  แถว Test ที่มีสำเนาเหมือนทุกฟีเจอร์ใน Train: {d['test_rows_with_exact_copy_in_train']:,} "
                  f"({pct(d['test_rows_with_exact_copy_in_train_share'])})")

            m_dup = bin_metrics(y_te[dup_in_test], pred_te[dup_in_test])
            m_new = bin_metrics(y_te[~dup_in_test], pred_te[~dup_in_test])
            report["rf_on_test_duplicated"] = m_dup
            report["rf_on_test_novel"] = m_new
            print("  RF แยกตามกลุ่ม Test:")
            print(f"    มีสำเนาใน Train : n={m_dup['n']:,} Recall={pct(m_dup['recall'])} FPR={pct(m_dup['fpr'])}")
            print(f"    ใหม่จริง        : n={m_new['n']:,} Recall={pct(m_new['recall'])} FPR={pct(m_new['fpr'])}")

            per_class = (pd.DataFrame({"label": ym_te.to_numpy(), "dup": dup_in_test})
                         .groupby("label")["dup"].agg(["size", "mean"]).sort_values("size", ascending=False))
            report["duplicate_share_by_class"] = {k: {"n": int(v["size"]), "dup_share": float(v["mean"])}
                                                   for k, v in per_class.iterrows()}
            print("  สัดส่วนแถว Test ที่ซ้ำกับ Train แยกตามคลาส (เรียงตามจำนวน):")
            for k, v in per_class.head(8).iterrows():
                print(f"    {k:<28} n={int(v['size']):>7,}  ซ้ำ {v['mean'] * 100:5.1f}%")

            # in-sample vs out-of-sample
            n = min(args.sample_train, len(X_tr))
            idx = np.random.RandomState(0).choice(len(X_tr), size=n, replace=False)
            X_s, y_s = X_tr.iloc[idx][features], y_tr.to_numpy()[idx]
            pred_s, p_s = rf_scores(rf, X_s)
            report["train_sample_metrics_rf"] = bin_metrics(y_s, pred_s)
            report["train_sample_confidence"] = confidence_report(y_s, pred_s, p_s)
            ms = report["train_sample_metrics_rf"]
            cs = report["train_sample_confidence"]
            print(f"  เทียบ in-sample (Train สุ่ม {n:,}) กับ Test:")
            print(f"    Train: Recall={pct(ms['recall'])} FPR={pct(ms['fpr'])} | แสดง 100.0% {pct(cs['share_displayed_100pct'])}")
            print(f"    Test : Recall={pct(report['test_metrics_rf']['recall'])} FPR={pct(report['test_metrics_rf']['fpr'])} "
                  f"| แสดง 100.0% {pct(c['share_displayed_100pct'])}")

    out_path = os.path.join(MODEL_DIR, "leakage_check.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n✅ บันทึก {out_path} (ใช้เวลา {time.time() - t0:.0f} วินาที)")
    print("หมายเหตุ: ผลนี้เป็นตัวชี้วัดเชิงตรวจสอบ ใช้ประกอบการตีความ ไม่ใช่ข้อสรุปในตัวเอง")


if __name__ == "__main__":
    main()
