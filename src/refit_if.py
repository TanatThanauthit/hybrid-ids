"""
ปรับเฉพาะ Isolation Forest โดยไม่เทรน RF ใหม่:
เลือกค่า contamination ใหม่ตามงบ FPR จาก Validation set -> ฝึก IF ใหม่ -> ประเมิน Test -> ลงทะเบียนในตาราง models

วิธีใช้ (รันจากโฟลเดอร์หลัก):
  python -m src.refit_if --dry-run          # ดูตารางผลของทุกค่า contamination โดยยังไม่แก้ไฟล์ใดๆ
  python -m src.refit_if                    # ใช้งบ IF_FPR_BUDGET จาก config.py
  python -m src.refit_if --budget 0.005     # กำหนดงบ FPR เอง (เช่น 0.5%)
"""
import argparse
import json
import os
import joblib
from src.data_split import get_splits
from src.rf_decision import rf_decide
from src.evaluation import compute_metrics, predict_systems
from src.train_if import tune_contamination, train_if
from src.model_registry import register_evaluation
from config import MODEL_DIR, IF_FPR_BUDGET


def run(fpr_budget=None, dry_run=False):
    budget = IF_FPR_BUDGET if fpr_budget is None else fpr_budget
    for name in ("rf_model.pkl", "selected_features.pkl"):
        if not os.path.exists(os.path.join(MODEL_DIR, name)):
            raise SystemExit(f"❌ ไม่พบ {name} — กรุณารัน main_train.py ก่อน")

    print("⏳ เตรียมข้อมูล (ขั้นตอนเดียวกับ main_train.py)...")
    s = get_splits()
    sel = list(joblib.load(os.path.join(MODEL_DIR, "selected_features.pkl")))
    rf = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    X_tr_normal = s["X_tr"][sel][s["y_tr"] == 0]
    X_val, X_te = s["X_val"][sel], s["X_te"][sel]

    rf_val_pred, _, _ = rf_decide(rf, X_val)
    best, table = tune_contamination(X_tr_normal, X_val, rf_val_pred, s["y_val"].to_numpy(),
                                     fpr_budget=budget, save=not dry_run)
    print(f"\nงบ Hybrid FPR = {budget:.2%}")
    print(table.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"\n✅ ค่า contamination ที่เลือก = {best}")
    if dry_run:
        print("(dry-run: ไม่มีการแก้ไฟล์ใดๆ)")
        return

    iforest = train_if(X_tr_normal, contamination=best, save=True)
    y_true = s["y_te"].to_numpy()
    rf_pred, _, if_pred, hybrid_pred = predict_systems(rf, iforest, X_te)
    test_metrics = {
        "Random Forest": compute_metrics(y_true, rf_pred),
        "Isolation Forest": compute_metrics(y_true, if_pred),
        "Hybrid (RF -> IF)": compute_metrics(y_true, hybrid_pred),
    }
    print("\nผลบน Test set (IF ที่ฝึกใหม่):")
    for n, m in test_metrics.items():
        print(f"  {n:<18} Prec={m['Precision']:.4f} Rec={m['Recall']:.4f} F1={m['F1']:.4f} FPR={m['FPR']:.4f}")
    with open(os.path.join(MODEL_DIR, "test_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(test_metrics, f, ensure_ascii=False, indent=2)
    try:
        ids, db_path = register_evaluation(test_metrics)
        print(f"✅ บันทึกลงตาราง models ({db_path}) model_id = {ids}")
    except Exception as e:
        print(f"⚠️ บันทึกลงตาราง models ไม่สำเร็จ: {e}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="เลือก contamination ของ IF ตามงบ FPR แล้วฝึก IF ใหม่ (ไม่เทรน RF)")
    ap.add_argument("--budget", type=float, default=None, help="เพดาน Hybrid FPR บน Validation เช่น 0.01 = 1%%")
    ap.add_argument("--dry-run", action="store_true", help="แสดงตารางผลเท่านั้น ไม่แก้ไฟล์")
    args = ap.parse_args()
    run(args.budget, args.dry_run)
