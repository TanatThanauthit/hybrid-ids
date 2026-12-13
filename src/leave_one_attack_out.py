import pandas as pd
import numpy as np
import os
import argparse
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import recall_score
from sklearn.model_selection import train_test_split
from imblearn.over_sampling import SMOTE
from src.preprocessing import load_cicids, clean_data
from src.train_if import train_if, load_chosen_contamination
from src.resampling import apply_smote
from src.rf_decision import rf_decide
from config import RF_PARAMS, MODEL_DIR, DATA_DIR, TOP_K_FEATURES, IF_CONTAMINATION_GRID

# สัดส่วน Normal ที่กันไว้เป็น Normal Test Set (ไม่ถูกใช้ตอนเทรน) และเพดานจำนวนแถวที่ใช้วัด FPR
NORMAL_TEST_SIZE = 0.2
NORMAL_TEST_MAX = 20000

def get_top_features(X_train, y_train, top_k=20):
    """เลือก Top-K ฟีเจอร์จาก Train set เท่านั้น (ในแต่ละรอบ LOAO)"""
    rf_fs = RandomForestClassifier(n_estimators=50, random_state=42, n_jobs=-1)
    rf_fs.fit(X_train, y_train)
    imp = pd.Series(rf_fs.feature_importances_, index=X_train.columns)
    return imp.nlargest(top_k).index.tolist()

def leave_one_attack_out(df, attack_classes, top_k=TOP_K_FEATURES, rf_mode="binary"):
    """rf_mode='binary' (ค่าเริ่มต้น = ผลหลักเดิม): RF สองคลาส + SMOTE ปรับสมดุลกับ Normal
       rf_mode='multiclass': เหมือนระบบที่ใช้งานจริง = RF หลายคลาส + SMOTE ต่อคลาส (เป้าหมายใน config) ตัดสินด้วย rf_decide"""
    results = []
    sweep = []   # ผลของทุกค่า contamination ในกริด (ใช้เลือก/รายงาน trade-off)
    if_contamination = load_chosen_contamination()   # ค่าที่ main_train.py เลือกจาก Validation set
    print(f"Isolation Forest contamination = {if_contamination}")
    print(f"จำนวนคุณลักษณะ (Top-K) ต่อรอบ = {top_k}")
    print(f"โหมด RF = {rf_mode}" + (" (ตรงกับระบบที่ใช้งาน: multi-class + SMOTE ต่อคลาส)" if rf_mode == "multiclass" else " (ผลหลักเดิม: สองคลาส + SMOTE ปรับสมดุล)"))
    for held_out in attack_classes:
        print(f"\n=== Held-out: {held_out} ===")
        train_df = df[df["Label"] != held_out]
        test_df = df[df["Label"] == held_out]
        if len(test_df) == 0:
            print(f"  ⚠️ ไม่มีข้อมูล {held_out} — ข้าม")
            continue

        # ✅ แยก Normal ส่วนหนึ่งเป็น Normal Test Set ก่อนทำอะไรทั้งสิ้น
        #    (ไม่ถูกใช้ในการเลือกฟีเจอร์ / SMOTE / เทรน RF และ IF) เพื่อให้ FPR วัดบนข้อมูลที่โมเดลไม่เคยเห็น
        #    Attack ที่เหลือยังอยู่ใน Train ครบ จึงไม่กระทบจำนวน Known Attack ที่ใช้เรียนรู้
        normal_all = train_df[train_df["is_attack"] == 0]
        attack_train = train_df[train_df["is_attack"] == 1]
        normal_train, normal_test_df = train_test_split(
            normal_all, test_size=NORMAL_TEST_SIZE, random_state=42
        )
        if len(normal_test_df) > NORMAL_TEST_MAX:
            normal_test_df = normal_test_df.sample(n=NORMAL_TEST_MAX, random_state=42)
        train_df = pd.concat([attack_train, normal_train], ignore_index=True)

        # แยก features/labels
        X_train_full = train_df.drop(columns=["Label", "is_attack"], errors="ignore").select_dtypes(include=[np.number])
        y_train = train_df["is_attack"]
        X_test_full = test_df.drop(columns=["Label", "is_attack"], errors="ignore").select_dtypes(include=[np.number])
        y_test_attack = np.ones(len(test_df))

        # ✅ เลือก Top-K จาก Train set เท่านั้น
        selected_features = get_top_features(X_train_full, y_train, top_k=top_k)
        X_train = X_train_full[selected_features]
        X_test = X_test_full[selected_features]

        if rf_mode == "multiclass":
            # ✅ เหมือน main_train.py: SMOTE ต่อคลาส (เฉพาะ Train) -> RF หลายคลาส ; IF ฝึกบน Normal จริงเท่านั้น
            X_train_bal, y_train_bal = apply_smote(X_train, train_df["Label"])
            X_train_normal = X_train[y_train.to_numpy() == 0]
            iforest = train_if(X_train_normal, contamination=if_contamination, save=False)
            rf = RandomForestClassifier(**RF_PARAMS).fit(X_train_bal, y_train_bal)
            predict_attack = lambda X: np.asarray(rf_decide(rf, X)[0]).astype(int)
        else:
            # ✅ SMOTE เฉพาะใน Train
            min_class_count = y_train.value_counts().min()
            k_neighbors = min(5, min_class_count - 1) if min_class_count > 1 else 1
            if k_neighbors >= 1:
                try:
                    smote = SMOTE(random_state=42, k_neighbors=k_neighbors)
                    X_train_bal, y_train_bal = smote.fit_resample(X_train, y_train)
                except Exception as e:
                    print(f"  ⚠️ SMOTE ล้มเหลว ({e}) — ใช้ข้อมูลเดิม")
                    X_train_bal, y_train_bal = X_train, y_train
            else:
                X_train_bal, y_train_bal = X_train, y_train

            # IF ฝึกบน Normal
            X_train_normal = X_train_bal[y_train_bal == 0]
            iforest = train_if(X_train_normal, contamination=if_contamination, save=False)

            # RF
            rf = RandomForestClassifier(**RF_PARAMS).fit(X_train_bal, y_train_bal)
            predict_attack = lambda X: rf.predict(X)
        rf_pred = predict_attack(X_test)
        if_pred = (iforest.predict(X_test) == -1).astype(int)
        hybrid_pred = np.where(rf_pred == 1, 1, if_pred)

        # ✅ วัด FPR บน Normal Test Set ที่แยกไว้ (ไม่เคยถูกใช้เทรน)
        X_normal_test = normal_test_df.drop(columns=["Label", "is_attack"], errors="ignore").select_dtypes(include=[np.number])[selected_features]
        
        rf_pred_normal = predict_attack(X_normal_test)
        if_pred_normal = (iforest.predict(X_normal_test) == -1).astype(int)
        hybrid_pred_normal = np.where(rf_pred_normal == 1, 1, if_pred_normal)

        results.append({
            "held_out_attack": held_out,
            "n_samples": len(test_df),
            "n_normal_test": len(normal_test_df),
            "RF_DetectionRate": recall_score(y_test_attack, rf_pred, zero_division=0),
            "IF_DetectionRate": recall_score(y_test_attack, if_pred, zero_division=0),
            "Hybrid_DetectionRate": recall_score(y_test_attack, hybrid_pred, zero_division=0),
            "RF_FPR": rf_pred_normal.mean(),
            "IF_FPR": if_pred_normal.mean(),
            "Hybrid_FPR": hybrid_pred_normal.mean(),
        })
        # ✅ Sweep ค่า contamination: IF ฝึกครั้งเดียว (contamination มีผลแค่เกณฑ์ตัดสิน ไม่กระทบโครงสร้างต้นไม้)
        #    แล้วคำนวณเกณฑ์ของแต่ละค่าจากคะแนนของ Normal ที่ใช้ฝึก ซึ่งให้ผลเท่ากับการฝึกใหม่ด้วยค่านั้นทุกประการ
        train_scores = iforest.score_samples(X_train_normal)
        attack_scores = iforest.score_samples(X_test)
        normal_scores = iforest.score_samples(X_normal_test)
        for c in IF_CONTAMINATION_GRID:
            offset = np.percentile(train_scores, 100.0 * c)
            if_det = (attack_scores < offset).astype(int)
            if_fa = (normal_scores < offset).astype(int)
            sweep.append({
                "held_out_attack": held_out,
                "n_samples": len(test_df),
                "contamination": c,
                "RF_DetectionRate": results[-1]["RF_DetectionRate"],
                "IF_DetectionRate": if_det.mean(),
                "Hybrid_DetectionRate": np.where(rf_pred == 1, 1, if_det).mean(),
                "RF_FPR": rf_pred_normal.mean(),
                "IF_FPR": if_fa.mean(),
                "Hybrid_FPR": np.where(rf_pred_normal == 1, 1, if_fa).mean(),
            })
        print(f"  RF={results[-1]['RF_DetectionRate']:.4f} | IF={results[-1]['IF_DetectionRate']:.4f} | Hybrid={results[-1]['Hybrid_DetectionRate']:.4f} | FPR={results[-1]['Hybrid_FPR']:.4f}")

    return pd.DataFrame(results), pd.DataFrame(sweep)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Leave-One-Attack-Out evaluation")
    parser.add_argument("--k", type=int, default=None,
                        help="จำนวนคุณลักษณะ Top-K (ไม่ระบุ = ใช้ config.TOP_K_FEATURES และบันทึกชื่อไฟล์เดิม; "
                             "ถ้าระบุ จะบันทึกเป็น *_k<K>.csv ไม่ทับผลหลัก)")
    parser.add_argument("--rf", choices=["binary", "multiclass"], default="binary",
                        help="โหมด RF ใน LOAO: binary = ผลหลักเดิม (ค่าเริ่มต้น) | multiclass = เหมือนระบบที่ใช้งาน \n                             (RF หลายคลาส + SMOTE ต่อคลาส) บันทึกเป็น *_mc.csv ไม่ทับผลหลัก")
    args = parser.parse_args()
    top_k = args.k if args.k is not None else TOP_K_FEATURES
    if top_k < 1:
        parser.error("--k ต้องมีค่าอย่างน้อย 1")
    suffix = (f"_k{args.k}" if args.k is not None else "") + ("_mc" if args.rf == "multiclass" else "")

    files = [os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")]
    if not files:
        print("❌ ไม่พบ CSV")
        exit(1)
    df = load_cicids(files)
    df = clean_data(df)

    attack_classes = [a for a in df["Label"].unique() if a != "BENIGN"]
    print(f"Attack classes ({len(attack_classes)}):")
    for a in attack_classes:
        print(f"  - {a}: {len(df[df['Label']==a]):,} samples")

    result_df, sweep_df = leave_one_attack_out(df, attack_classes, top_k=top_k, rf_mode=args.rf)
    print("\n=== สรุปผล Leave-One-Attack-Out ===")
    print(result_df.to_string(index=False))

    out_path = os.path.join(MODEL_DIR, f"leave_one_attack_out_results{suffix}.csv")
    result_df.to_csv(out_path, index=False)
    print(f"\n✅ บันทึกผลลัพธ์ที่ {out_path}")

    # สรุปการเปรียบเทียบค่า contamination: ประโยชน์ต่อ Unknown Attack เทียบกับต้นทุน False Alarm
    sweep_df["Hybrid_Gain_over_RF"] = sweep_df["Hybrid_DetectionRate"] - sweep_df["RF_DetectionRate"]
    summary = sweep_df.groupby("contamination").agg(
        Mean_RF_Detection=("RF_DetectionRate", "mean"),
        Mean_Hybrid_Detection=("Hybrid_DetectionRate", "mean"),
        Mean_Gain=("Hybrid_Gain_over_RF", "mean"),
        Classes_Gain_ge_5pt=("Hybrid_Gain_over_RF", lambda g: int((g >= 0.05).sum())),
        Mean_RF_FPR=("RF_FPR", "mean"),
        Mean_Hybrid_FPR=("Hybrid_FPR", "mean"),
    ).reset_index()
    print("\n=== เปรียบเทียบค่า contamination (เฉลี่ยทุก Held-out class) ===")
    print(summary.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    out_sweep = os.path.join(MODEL_DIR, f"leave_one_attack_out_sweep{suffix}.csv")
    sweep_df.to_csv(out_sweep, index=False)
    print(f"✅ บันทึกผลทุกค่า contamination ที่ {out_sweep}")