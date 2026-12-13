import os
import sys
import json
import joblib
from sklearn.model_selection import train_test_split
from src.preprocessing import load_cicids, clean_data, split_features_labels
from src.feature_selection import select_features_rf
from src.train_rf import train_rf
from src.train_if import train_if, tune_contamination
from src.resampling import apply_smote
from src.rf_decision import rf_decide
from src.evaluation import compute_metrics, predict_systems
from src.model_registry import register_evaluation
from config import DATA_DIR, MODEL_DIR, TOP_K_FEATURES, SMOTE_TARGET_PER_CLASS, IF_FPR_BUDGET

if __name__ == "__main__":
    print("=== 1. Load CICIDS2017 ===")
    files = [os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")]
    if not files:
        print("❌ ไม่พบ CSV ใน data/")
        sys.exit(1)
    df = load_cicids(files)
    df = clean_data(df)
    print(f"Loaded {len(df):,} rows")

    print("\n=== 2. Split 60:20:20 (Stratified) ===")
    X, y_bin, y_multi = split_features_labels(df)
    print(f"Features: {X.shape[1]} | Samples: {X.shape[0]}")
    
    # 60% Train, 20% Val, 20% Test
    X_tr, X_temp, y_tr, y_temp, ym_tr, ym_temp = train_test_split(
        X, y_bin, y_multi, test_size=0.4, random_state=42, stratify=y_multi
    )
    X_val, X_te, y_val, y_te, ym_val, ym_te = train_test_split(
        X_temp, y_temp, ym_temp, test_size=0.5, random_state=42, stratify=ym_temp
    )
    print(f"Train: {len(X_tr):,} | Validation: {len(X_val):,} | Test: {len(X_te):,}")

    print(f"\n=== 3. Feature Selection (Top-{TOP_K_FEATURES} จาก Train เท่านั้น) ===")
    selected = select_features_rf(X_tr, y_tr, top_k=TOP_K_FEATURES)
    X_tr_s = X_tr[selected]
    X_val_s = X_val[selected]
    X_te_s = X_te[selected]

    print(f"\n=== 4. SMOTE (เฉพาะ Train: เพิ่มคลาสที่มีน้อยกว่า {SMOTE_TARGET_PER_CLASS:,} ตัวอย่างจนถึงเป้าหมาย) ===")
    X_tr_bal, ym_tr_bal = apply_smote(X_tr_s, ym_tr)

    print("\n=== 5. Train Random Forest (multi-class: ระบุชนิดโจมตี) ===")
    rf = train_rf(X_tr_bal, ym_tr_bal, X_val_s, ym_val)

    print("\n=== 6. Train Isolation Forest (เฉพาะ Normal) ===")
    X_tr_normal = X_tr_s[y_tr == 0]   # Normal จริงเท่านั้น (ไม่รวมข้อมูลสังเคราะห์จาก SMOTE)
    print(f"Normal samples for IF: {len(X_tr_normal)}")

    print(f"เลือกค่า contamination จาก Validation set (เกณฑ์: ค่ามากที่สุดที่ Hybrid FPR ไม่เกิน {IF_FPR_BUDGET:.2%})...")
    rf_val_pred, _, _ = rf_decide(rf, X_val_s)
    best_c, search = tune_contamination(X_tr_normal, X_val_s, rf_val_pred, y_val.to_numpy())
    print(search.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"✅ เลือก contamination = {best_c}")
    iforest = train_if(X_tr_normal, contamination=best_c, save=True)

    print("\n=== 7. ประเมินบน Test set (20%) และบันทึกผล ===")
    y_true = y_te.to_numpy()
    rf_pred, _, if_pred, hybrid_pred = predict_systems(rf, iforest, X_te_s)
    test_metrics = {
        "Random Forest": compute_metrics(y_true, rf_pred),
        "Isolation Forest": compute_metrics(y_true, if_pred),
        "Hybrid (RF -> IF)": compute_metrics(y_true, hybrid_pred),
    }
    for name, m in test_metrics.items():
        print(f"  {name:<18} Acc={m['Accuracy']:.4f} Prec={m['Precision']:.4f} "
              f"Rec={m['Recall']:.4f} F1={m['F1']:.4f} FPR={m['FPR']:.4f}")

    # บันทึก Test split ให้ ablation_study.py / evaluate_metrics.py ใช้ข้อมูลชุดเดียวกัน
    joblib.dump({"X": X_te_s, "y_bin": y_te, "y_multi": ym_te},
                os.path.join(MODEL_DIR, "test_split.pkl"), compress=3)
    with open(os.path.join(MODEL_DIR, "test_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(test_metrics, f, ensure_ascii=False, indent=2)
    print(f"  ✅ บันทึก test_split.pkl และ test_metrics.json ที่ {MODEL_DIR}")

    # บันทึกลงตาราง models (Hybrid เป็นแถวสุดท้าย = โมเดลล่าสุดที่ Web Dashboard อ้างอิง)
    try:
        ids, db_path = register_evaluation(test_metrics)
        print(f"  ✅ บันทึกลงตาราง models ({db_path}) model_id = {ids}")
    except Exception as e:
        print(f"  ⚠️ บันทึกลงตาราง models ไม่สำเร็จ (ไม่กระทบโมเดลที่เทรนแล้ว): {e}")

    print("\n✅ เสร็จสิ้น! โมเดลพร้อมใช้งาน")