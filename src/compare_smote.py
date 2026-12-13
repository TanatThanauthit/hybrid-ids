import os
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from src.data_split import get_splits
from src.resampling import apply_smote
from src.rf_decision import rf_decide, BENIGN_LABEL
from src.evaluation import compute_metrics
from src.train_if import train_if, load_chosen_contamination
from config import MODEL_DIR, RF_PARAMS

ARMS = {"noSMOTE": False, "SMOTE": True}


def prepare_data():
    """
    สร้าง Train/Test ผ่าน src.data_split.get_splits (ขั้นตอนเดียวกับ main_train.py ทุกประการ)
    ซึ่งตรวจให้ด้วยว่า Test ตรงกับ test_split.pkl ที่ main_train.py บันทึกไว้ — กัน pipeline คลาดเคลื่อน
    ใช้ฟีเจอร์จาก selected_features.pkl (คัดจาก Train ชุดเดียวกัน) โดยไม่เขียนทับไฟล์โมเดลใดๆ
    """
    feat_path = os.path.join(MODEL_DIR, "selected_features.pkl")
    if not os.path.exists(feat_path):
        raise SystemExit("❌ ไม่พบ selected_features.pkl — กรุณารัน main_train.py ก่อน")
    s = get_splits(check_saved=True)
    sel = list(joblib.load(feat_path))
    return s["X_tr"][sel], s["y_tr"], s["ym_tr"], s["X_te"][sel], s["y_te"], s["ym_te"]


def fit_rf(X_tr, ym_tr, use_smote):
    X_fit, ym_fit = X_tr, ym_tr
    if use_smote:
        X_fit, ym_fit = apply_smote(X_tr, ym_tr)
        if len(X_fit) <= len(X_tr):   # กันกรณีส่งป้ายผิด (เช่น Normal/Attack สองคลาส) แล้ว SMOTE ไม่ทำงาน
            raise RuntimeError("SMOTE ไม่ได้เพิ่มข้อมูล — ต้องส่งป้ายหลายคลาส (Label) ให้ apply_smote ไม่ใช่ป้าย Normal/Attack")
    return RandomForestClassifier(**RF_PARAMS).fit(X_fit, ym_fit), len(X_fit)


def run():
    print("🔬 เปรียบเทียบผลของ SMOTE (RF แบบ multi-class, ประเมินบน Test set)")
    print("⏳ เตรียมข้อมูล (ขั้นตอนเดียวกับ main_train.py)...")
    X_tr, y_tr, ym_tr, X_te, y_te, ym_te = prepare_data()
    y_true, labels = y_te.to_numpy(), ym_te.to_numpy()

    # IF ไม่ได้รับผลจาก SMOTE (ฝึกจาก Normal จริงเท่านั้น) จึงใช้ตัวเดียวกันทั้งสองฝั่ง
    c = load_chosen_contamination()
    print(f"IF contamination = {c}")
    iforest = train_if(X_tr[y_tr == 0], contamination=c, save=False)
    if_pred = (iforest.predict(X_te) == -1).astype(int)

    preds = {}
    metric_rows = []
    for arm, use_smote in ARMS.items():
        print(f"\n{'=' * 70}\n🔬 {arm}\n{'=' * 70}")
        rf, n_fit = fit_rf(X_tr, ym_tr, use_smote)
        print(f"   จำนวนแถวที่ใช้เทรน RF: {n_fit:,}")
        rf_pred, rf_type, _ = rf_decide(rf, X_te)
        preds[arm] = (rf_pred, rf_type)
        for model, p in [("RF", rf_pred), ("IF", if_pred), ("Hybrid", np.where(rf_pred == 1, 1, if_pred))]:
            m = compute_metrics(y_true, p)
            metric_rows.append({"Experiment": arm, "Model": model, **{k: m[k] for k in ["Precision", "Recall", "F1", "FPR", "TP", "FP", "TN", "FN"]}})

    metrics = pd.DataFrame(metric_rows)
    print(f"\n{'=' * 70}\n📋 สรุป (Test set, Normal vs Attack)\n{'=' * 70}")
    for model in ["RF", "IF", "Hybrid"]:
        a = metrics[(metrics.Experiment == "noSMOTE") & (metrics.Model == model)].iloc[0]
        b = metrics[(metrics.Experiment == "SMOTE") & (metrics.Model == model)].iloc[0]
        print(f"\n{model}:")
        for k in ["Precision", "Recall", "F1", "FPR"]:
            print(f"  {k:<10} noSMOTE={a[k]:.4f}  SMOTE={b[k]:.4f}  ต่าง={b[k] - a[k]:+.4f}")
        print(f"  FP (Normal เตือนผิด) noSMOTE={int(a.FP):,}  SMOTE={int(b.FP):,} | FN (พลาด Attack) noSMOTE={int(a.FN):,}  SMOTE={int(b.FN):,}")

    # ผลรายคลาส: ตรงนี้คือที่ที่ SMOTE ควรมีผลมากที่สุด
    normal_mask = y_true == 0
    rows = []
    for cls in sorted(set(labels) - {BENIGN_LABEL}):
        m = labels == cls
        row = {"Class": cls, "n_test": int(m.sum())}
        for arm, (rf_pred, rf_type) in preds.items():
            det = m & (rf_pred == 1)
            row[f"Detect_{arm}"] = rf_pred[m].mean()
            row[f"TypeAcc_{arm}"] = (rf_type[det] == cls).mean() if det.any() else float("nan")
            row[f"NormalFP_{arm}"] = int(((rf_pred == 1) & normal_mask & (rf_type == cls)).sum())
        rows.append(row)
    per_class = pd.DataFrame(rows)
    print(f"\n{'=' * 70}\n📋 รายคลาส (Detect = ตรวจเจอว่าเป็น Attack, TypeAcc = ระบุชนิดถูกจากที่ตรวจเจอ,"
          f"\n   NormalFP = Normal ที่ถูกเตือนผิดและทายเป็นชนิดนั้น)\n{'=' * 70}")
    print(per_class.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    out1 = os.path.join(MODEL_DIR, "smote_comparison.csv")
    out2 = os.path.join(MODEL_DIR, "smote_comparison_per_class.csv")
    metrics.to_csv(out1, index=False)
    per_class.to_csv(out2, index=False)
    print(f"\n✅ บันทึกผลที่ {out1} และ {out2}")


if __name__ == "__main__":
    run()
