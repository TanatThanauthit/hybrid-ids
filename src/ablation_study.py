import os
import time
import joblib
import numpy as np
import pandas as pd
from hybrid_engine import HybridDetector
from src.evaluation import compute_metrics, predict_systems
from src.rf_decision import rf_decide
from config import MODEL_DIR

# จำนวน flow ที่ใช้วัดเวลาต่อ flow และตรวจความสอดคล้องกับ HybridDetector
LATENCY_SAMPLE = 500
CONSISTENCY_SAMPLE = 200


def get_test_set():
    """โหลด Test set (20%) ที่ main_train.py บันทึกไว้ — เป็นข้อมูลที่โมเดลไม่เคยเห็นตอนเทรน/เลือกฟีเจอร์"""
    path = os.path.join(MODEL_DIR, "test_split.pkl")
    if not os.path.exists(path):
        raise SystemExit(f"❌ ไม่พบ {path} — กรุณารัน main_train.py ก่อน")
    d = joblib.load(path)
    print(f"   Test: {len(d['X']):,} flows")
    return d["X"], d["y_bin"], d["y_multi"]


def measure_latency(detector, X, n):
    """
    วัดเวลาอนุมานต่อ flow (ms) ผ่านโมเดลของ HybridDetector (ตั้งค่าเดียวกับระบบจริง: n_jobs=1)
    - RF only / IF only: เรียกโมเดลตรงๆ
    - Hybrid engine: predict_flow ทั้งขั้นตอน (สร้าง DataFrame -> RF -> IF เฉพาะเมื่อ RF ว่า Normal -> ประเมินความเสี่ยง)
    ไม่รวมเวลาบันทึก DB / ส่ง LINE
    """
    sample = X.sample(n=min(n, len(X)), random_state=42)
    rows = [sample.iloc[[i]] for i in range(len(sample))]   # DataFrame 1 แถว (คงชื่อฟีเจอร์)
    flows = [r.iloc[0].to_dict() for r in rows]
    t = {"RF only": [], "IF only": [], "Hybrid engine (predict_flow)": [], "IF -> RF (A, cascade)": []}
    for r, flow in zip(rows, flows):
        s0 = time.perf_counter()
        rf_decide(detector.rf, r)
        t["RF only"].append((time.perf_counter() - s0) * 1000)

        s0 = time.perf_counter()
        detector.iforest.score_samples(r)
        t["IF only"].append((time.perf_counter() - s0) * 1000)

        s0 = time.perf_counter()
        detector.predict_flow(flow)
        t["Hybrid engine (predict_flow)"].append((time.perf_counter() - s0) * 1000)

        # IF -> RF (แบบ A): IF เป็นด่านแรก, RF ทำงานเฉพาะ flow ที่ IF เตือนว่าผิดปกติ
        s0 = time.perf_counter()
        if detector.iforest.predict(r)[0] == -1:
            rf_decide(detector.rf, r)
        t["IF -> RF (A, cascade)"].append((time.perf_counter() - s0) * 1000)
    return {k: {"mean_ms": float(np.mean(v)), "p95_ms": float(np.percentile(v, 95)), "max_ms": float(np.max(v))} for k, v in t.items()}


def check_consistency(detector, X, hybrid_pred_series, n, mode="rf_first"):
    """ตรวจว่าผล Hybrid แบบ batch ในสคริปต์นี้ ตรงกับ HybridDetector ตามโหมดที่ระบุ (ค่าเริ่มต้น rf_first ที่ระบบจริงใช้)"""
    sample = X.sample(n=min(n, len(X)), random_state=1)
    mismatch = 0
    for idx, row in sample.iterrows():
        res = detector.predict_flow(row.to_dict(), mode=mode)
        pred = 0 if res["detection_type"] == "Normal Traffic" else 1
        if pred != int(hybrid_pred_series.loc[idx]):
            mismatch += 1
    return mismatch, len(sample)


def run_ablation():
    print("⏳ โหลด Test set ที่ main_train.py บันทึกไว้...")
    X_te, y_te, ym_te = get_test_set()

    rf = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    iforest = joblib.load(os.path.join(MODEL_DIR, "if_model.pkl"))
    features = list(rf.feature_names_in_)
    missing = [f for f in features if f not in X_te.columns]
    if missing:
        raise SystemExit(f"❌ โมเดลต้องการฟีเจอร์ที่ไม่มีใน Test set: {missing[:5]}")
    X = X_te[features]
    y_true = y_te.to_numpy()
    labels = ym_te.to_numpy()

    print("⏳ กำลังทำนายบน Test set...")
    rf_pred, rf_type, if_pred, hybrid_pred = predict_systems(rf, iforest, X)   # Cascade: RF ก่อน -> IF เฉพาะที่ RF ว่า Normal

    # ---- Cascade แบบ IF ก่อน -> RF (คำนวณจากผลทำนายของ RF และ IF ชุดเดียวกัน) ----
    # แบบ A: IF เป็นตัวกรอง flow ที่ IF เตือนจึงเป็น Attack, RF ใช้แยก Known/Unknown เท่านั้น
    # แบบ B: IF เตือน และ RF ยืนยันว่าเป็น Attack จึงถือเป็น Attack (AND)
    if_to_rf_a = np.asarray(if_pred).astype(int)
    if_to_rf_b = np.asarray(if_pred).astype(int) & np.asarray(rf_pred).astype(int)

    # ---- 1) เมทริกซ์ประสิทธิภาพ ----
    systems = {
        "RF only": rf_pred,
        "IF only": if_pred,
        "Hybrid (RF -> IF)": hybrid_pred,
        "Hybrid (IF -> RF) A: IF gate": if_to_rf_a,
        "Hybrid (IF -> RF) B: IF+RF confirm": if_to_rf_b,
    }
    result = pd.DataFrame({name: compute_metrics(y_true, p) for name, p in systems.items()}).T
    result.index.name = "System"
    result[["TP", "FP", "TN", "FN"]] = result[["TP", "FP", "TN", "FN"]].astype(int)

    # ---- 2) IF ใน Hybrid ช่วยอะไร ----
    rescued = (rf_pred == 0) & (if_pred == 1)           # RF พลาด/ว่า Normal แต่ IF จับได้
    extra_tp = int((y_true[rescued] == 1).sum())
    extra_fp = int((y_true[rescued] == 0).sum())

    # ---- 3) Recall แยกตามชนิดโจมตี ----
    per_class = []
    for lab in sorted(set(labels) - {"BENIGN"}):
        m = labels == lab
        det = m & (rf_pred == 1)   # แถวของชนิดนี้ที่ RF ตรวจเจอ -> ดูว่าระบุชนิดถูกหรือไม่
        per_class.append({
            "Attack": lab, "n": int(m.sum()),
            "RF_Recall": rf_pred[m].mean(), "IF_Recall": if_pred[m].mean(),
            "Hybrid_Recall": hybrid_pred[m].mean(),
            "IFtoRF_B_Recall": if_to_rf_b[m].mean(),   # แบบ A เท่ากับ IF_Recall
            "RF_TypeAcc": (rf_type[det] == lab).mean() if det.any() else float("nan"),
        })
    per_class = pd.DataFrame(per_class)

    # ---- 4) เวลา + ความสอดคล้องกับระบบจริง ----
    detector = HybridDetector(model_dir=MODEL_DIR)   # โหลดโมเดลตามที่ระบบจริงตั้งค่า (n_jobs=1)
    print("⏳ วัดเวลาต่อ flow (ผ่านโมเดลของ HybridDetector)...")
    latency = measure_latency(detector, X, LATENCY_SAMPLE)

    print("⏳ ตรวจความสอดคล้องกับ HybridDetector...")
    mismatch, n_checked = check_consistency(
        detector, X, pd.Series(hybrid_pred, index=X.index), CONSISTENCY_SAMPLE
    )

    # ---- แสดงผล ----
    print("\n" + "=" * 92)
    print(f"Ablation Study บน Test set ({len(X):,} flows: Attack {int(y_true.sum()):,} / Normal {int((y_true == 0).sum()):,})")
    print("=" * 92)
    show = result.copy()
    for c in ["Accuracy", "Precision", "Recall", "F1", "FPR"]:
        show[c] = show[c].map(lambda v: f"{v:.4f}")
    print(show.to_string())

    print("\n--- บทบาทของ IF ใน Hybrid ---")
    print(f"RF ตรวจเจอ (Known)            : {int(rf_pred.sum()):,}")
    print(f"IF ช่วยจับเพิ่ม (Unknown)      : {int(rescued.sum()):,}  "
          f"(Attack จริง +{extra_tp:,} | Normal ถูกเตือนผิด +{extra_fp:,})")

    print("\n--- IF -> RF (แบบ A: IF เป็นตัวกรอง, RF แยก Known/Unknown) ---")
    if_flag = np.asarray(if_pred).astype(int) == 1
    rf_flag = np.asarray(rf_pred).astype(int) == 1
    for name, m in [("Known (IF เตือน + RF ยืนยัน)", if_flag & rf_flag),
                    ("Unknown (IF เตือน + RF ว่า Normal)", if_flag & ~rf_flag)]:
        print(f"{name:<36}: {int(m.sum()):,}  (Attack จริง {int((y_true[m] == 1).sum()):,} | Normal เตือนผิด {int((y_true[m] == 0).sum()):,})")
    or_mismatch = int((((np.asarray(rf_pred).astype(int)) | (np.asarray(if_pred).astype(int))) != np.asarray(hybrid_pred).astype(int)).sum())
    print(f"ตรวจ: RF OR IF (if_first เดิม) ต่างจาก Hybrid (RF -> IF) {or_mismatch:,} flow (คาดว่า 0)")

    det_all = (rf_pred == 1) & (y_true == 1)
    print(f"\nความถูกต้องของการระบุชนิดโจมตี (เฉพาะที่ RF ตรวจเจอ): {(rf_type[det_all] == labels[det_all]).mean():.4f}")
    print("\n--- Recall แยกตามชนิดโจมตี (RF_TypeAcc = ระบุชนิดถูกกี่ส่วนจากที่ตรวจเจอ) ---")
    pc = per_class.copy()
    for c in ["RF_Recall", "IF_Recall", "Hybrid_Recall", "IFtoRF_B_Recall", "RF_TypeAcc"]:
        pc[c] = pc[c].map(lambda v: f"{v:.4f}")
    print(pc.to_string(index=False))

    print("\n--- เวลาอนุมานโมเดลต่อ flow (ms) ---")
    for k, v in latency.items():
        print(f"{k:<30} mean={v['mean_ms']:.2f}  p95={v['p95_ms']:.2f}  max={v['max_ms']:.2f}")

    print(f"\nตรวจสอบกับ HybridDetector (rf_first): ไม่ตรงกัน {mismatch}/{n_checked} flow")
    if mismatch:
        print("⚠️ ผล Hybrid ในสคริปต์นี้ไม่ตรงกับ hybrid_engine.py — ตรวจสอบก่อนนำตัวเลขไปใช้ในรายงาน")

    try:
        mm2, n2 = check_consistency(
            detector, X, pd.Series(hybrid_pred, index=X.index), CONSISTENCY_SAMPLE, mode="if_first"
        )
        print(f"ตรวจสอบกับ HybridDetector (if_first เดิม): ต่างจาก RF -> IF {mm2}/{n2} flow (คาดว่า 0 เพราะเป็น OR เหมือนกัน)")
    except Exception as e:
        print(f"⚠️ ตรวจโหมด if_first ไม่สำเร็จ: {type(e).__name__}: {e}")

    # ---- บันทึกผล ----
    out_main = os.path.join(MODEL_DIR, "ablation_results.csv")
    out_class = os.path.join(MODEL_DIR, "ablation_per_class.csv")
    result.to_csv(out_main)
    per_class.to_csv(out_class, index=False)
    print(f"\n✅ บันทึกผลที่ {out_main} และ {out_class}")
    print("=" * 92)


if __name__ == "__main__":
    run_ablation()
