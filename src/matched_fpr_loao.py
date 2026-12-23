"""
src/matched_fpr_loao.py -- Leave-One-Attack-Out แบบเทียบ RF กับ Hybrid ที่ "งบ FPR เท่ากัน"

คำถาม: ประโยชน์ของ Isolation Forest (IF) มาจากตัว IF เอง หรือเพียงเพราะ Hybrid ยอมให้ FPR สูงกว่า RF?
ระบบที่เทียบในแต่ละงบ FPR (เกณฑ์ทุกตัวเลือกจาก Normal Validation เท่านั้น ไม่ใช้การโจมตีที่กันออกหรือ Normal Test):
  RF_default : RF ที่เกณฑ์ P(โจมตี) > 0.5 (จุดอ้างอิง ไม่ปรับตามงบ)
  RF_matched : RF ที่ลดเกณฑ์ลงจน FPR บน Validation ไม่เกินงบ
  Hybrid     : RF > 0.5 แล้วใช้งบ FPR ที่เหลือกับ IF

วิธีรัน (จากโฟลเดอร์หลัก):
  python -m src.matched_fpr_loao --seeds 42              # รอบแรก
  python -m src.matched_fpr_loao                         # seed 42,1,2 (ข้ามรอบที่ทำเสร็จแล้ว)
  python -m src.matched_fpr_loao --summary               # สรุปจากไฟล์ผลเดิม ไม่ฝึกโมเดล

เขียนเฉพาะ models/matched_fpr_loao_v2*.csv ไม่ทับโมเดลหรือผลเดิม หยุดกลางคันแล้วรันคำสั่งเดิมเพื่อทำต่อได้
ถ้าเปลี่ยนข้อมูลหรือพารามิเตอร์ใน config.py ให้ย้ายไฟล์ผลเดิมออกก่อน

v2: ปัดคะแนนเป็นทศนิยม 9 ตำแหน่งก่อนเทียบเกณฑ์ เพราะ n_jobs=-1 รวมผลต้นไม้ไม่เรียงลำดับ ทำให้ค่าที่ควรเท่ากัน
ต่างกันระดับ 1e-16 ระหว่างการทำนายแต่ละครั้ง flow ที่คะแนนเท่ากับเกณฑ์จึงหลุดเกินงบ FPR ได้ (ห้ามรวมกับผลฉบับแรก)

ต่างจาก leave_one_attack_out.py: กัน Normal อีก 10% เป็น Validation (จึงเหลือ Normal ฝึก 70% แทน 80%)
และวัด FPR บน Normal Test ทั้ง 20% (ไม่จำกัด 20,000 แถว) ตัวเลขจึงไม่ตรงกับผลเดิมทุกหลัก
"""
import argparse
import os
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.model_selection import train_test_split

from config import DATA_DIR, IF_PARAMS, MODEL_DIR, RF_PARAMS
from src.preprocessing import clean_data, load_cicids, split_features_labels
from src.resampling import apply_smote
from src.rf_decision import ATTACK_THRESHOLD, BENIGN_LABEL, rf_decide

RAW = os.path.join(MODEL_DIR, "matched_fpr_loao_v2.csv")
SUMMARY = os.path.join(MODEL_DIR, "matched_fpr_loao_v2_summary.csv")
PER_CLASS = os.path.join(MODEL_DIR, "matched_fpr_loao_v2_per_class.csv")
RARE = ["Heartbleed", "Infiltration"]     # ตัวอย่างน้อยมาก รายงานค่าเฉลี่ยแบบตัดออกคู่กันด้วย
SCORE_DECIMALS = 9                        # ปัดคะแนนก่อนเทียบเกณฑ์ (ดูหมายเหตุ v2 ด้านบน)
HIGH_ALERT_SCORE = 0.75                   # เกณฑ์ High ของ Unknown Anomaly ใน risk_assessment.py


def cut_for(scores, allowed):
    """เกณฑ์ต่ำสุดที่จำนวน scores > เกณฑ์ ไม่เกิน allowed แถว (allowed <= 0 = ไม่ให้ผ่านเลย)"""
    if allowed <= 0:
        return np.inf
    if allowed >= len(scores):
        return -np.inf
    return float(np.sort(scores)[-allowed - 1])


def run_round(X, y, held_out, seed, ks, budgets):
    normal = np.where(y == BENIGN_LABEL)[0]
    held = np.where(y == held_out)[0]
    known = np.where((y != BENIGN_LABEL) & (y != held_out))[0]
    n_rest, n_test = train_test_split(normal, test_size=0.2, random_state=seed)
    n_train, n_val = train_test_split(n_rest, test_size=0.125, random_state=seed)
    train = np.concatenate([known, n_train])

    # จัดอันดับคุณลักษณะครั้งเดียวจาก Train ของรอบนี้ แล้วใช้ร่วมกันทุกค่า k (วิธีเดียวกับ leave_one_attack_out.py)
    ranker = RandomForestClassifier(n_estimators=50, random_state=seed, n_jobs=-1)
    ranker.fit(X.iloc[train], (y[train] != BENIGN_LABEL).astype(int))
    order = X.columns[np.argsort(-ranker.feature_importances_, kind="stable")]

    rows = []
    for k in ks:
        cols = list(order[:k])
        X_bal, y_bal = apply_smote(X[cols].iloc[train], pd.Series(y[train]), random_state=seed)
        rf = RandomForestClassifier(**{**RF_PARAMS, "random_state": seed}).fit(X_bal, y_bal)
        iforest = IsolationForest(**{**IF_PARAMS, "random_state": seed}).fit(X[cols].iloc[n_train])
        p_val, p_test, p_held = (np.round(rf_decide(rf, X[cols].iloc[i])[2], SCORE_DECIMALS) for i in (n_val, n_test, held))
        s_val, s_test, s_held = (np.round(-iforest.score_samples(X[cols].iloc[i]), SCORE_DECIMALS) for i in (n_val, n_test, held))

        for budget in budgets:
            allowed = int(np.floor(budget * len(n_val)))
            rf_cut = cut_for(p_val, allowed)
            passed = p_val <= ATTACK_THRESHOLD              # Normal ที่ RF ปล่อยผ่านไปถึง IF
            if_cut = cut_for(s_val[passed], allowed - int((~passed).sum()))
            rescued = (p_held <= ATTACK_THRESHOLD) & (s_held > if_cut)
            rows.append({
                "seed": seed, "k": k, "budget": budget, "held_out_attack": held_out, "n_samples": len(held),
                "RF_default_DR": (p_held > ATTACK_THRESHOLD).mean(),
                "RF_matched_DR": (p_held > rf_cut).mean(),
                "Hybrid_DR": ((p_held > ATTACK_THRESHOLD) | (s_held > if_cut)).mean(),
                "RF_matched_ValFPR": (p_val > rf_cut).mean(),
                "Hybrid_ValFPR": ((p_val > ATTACK_THRESHOLD) | (s_val > if_cut)).mean(),
                "RF_default_FPR": (p_test > ATTACK_THRESHOLD).mean(),
                "RF_matched_FPR": (p_test > rf_cut).mean(),
                "Hybrid_FPR": ((p_test > ATTACK_THRESHOLD) | (s_test > if_cut)).mean(),
                "RF_cut": rf_cut, "IF_cut": if_cut,
                "IF_rescued": int(rescued.sum()),
                "IF_rescued_High": int((rescued & (s_held >= HIGH_ALERT_SCORE)).sum()),
            })
    return rows


def summarize(raw):
    raw = raw.copy()
    raw["Hybrid_minus_RFmatched"] = raw["Hybrid_DR"] - raw["RF_matched_DR"]
    metrics = ["RF_default_DR", "RF_matched_DR", "Hybrid_DR", "Hybrid_minus_RFmatched",
               "RF_default_FPR", "RF_matched_FPR", "Hybrid_FPR"]
    out = []
    for scope, d in (("all", raw), ("no_rare", raw[~raw["held_out_attack"].isin(RARE)])):
        # เฉลี่ยข้ามคลาสในแต่ละ seed ก่อน แล้วจึงหาค่าเฉลี่ยและ SD ข้าม seed
        per_seed = d.groupby(["k", "budget", "seed"])[metrics].mean()
        g = per_seed.groupby(["k", "budget"])
        t = g.mean()
        t["diff_SD_seeds"] = g["Hybrid_minus_RFmatched"].std()
        t["n_seeds"] = g.size()
        t["n_classes"] = d.groupby(["k", "budget"])["held_out_attack"].nunique()
        t.insert(0, "scope", scope)
        out.append(t.reset_index())
    summary = pd.concat(out, ignore_index=True)
    per_class = raw.groupby(["k", "budget", "held_out_attack"]).agg(
        n_samples=("n_samples", "first"), n_seeds=("seed", "nunique"),
        RF_default_DR=("RF_default_DR", "mean"), RF_matched_DR=("RF_matched_DR", "mean"),
        Hybrid_DR=("Hybrid_DR", "mean"), diff=("Hybrid_minus_RFmatched", "mean"),
        diff_SD_seeds=("Hybrid_minus_RFmatched", "std"),
        IF_rescued=("IF_rescued", "sum"), IF_rescued_High=("IF_rescued_High", "sum")).reset_index()
    return summary, per_class


def report(raw):
    summary, per_class = summarize(raw)
    summary.to_csv(SUMMARY, index=False)
    per_class.to_csv(PER_CLASS, index=False)
    counts = raw.groupby(["k", "budget", "seed"])["held_out_attack"].nunique()
    if counts.nunique() > 1:
        print("\n⚠️ บาง seed ยังรันไม่ครบทุกคลาส ค่าเฉลี่ยข้าม seed ยังเทียบกันไม่ได้ ให้รันคำสั่งเดิมต่อจนครบ")
    print("\n=== ค่าเฉลี่ย (scope: all = ทุกคลาส, no_rare = ตัด Heartbleed และ Infiltration) ===")
    print(summary.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print("Hybrid_minus_RFmatched > 0 = Hybrid ดีกว่า RF ที่งบเดียวกัน (ตรวจด้วยว่า RF_matched_FPR กับ Hybrid_FPR ใกล้กันจริง)")
    over = summary[summary["RF_default_FPR"] > summary["budget"]]
    if len(over):
        print("⚠️ งบ " + ", ".join(sorted({f"{b:.2%}" for b in over["budget"]})) +
              " ต่ำกว่า FPR ของ RF ที่เกณฑ์ 0.5 อยู่แล้ว จึงเทียบไม่ยุติธรรม (Hybrid ใช้ FPR เกินงบ) อย่าใช้แถวเหล่านี้สรุป")
    fit = raw[raw["RF_default_FPR"] <= raw["budget"]]
    off = fit[fit[["RF_matched_FPR", "Hybrid_FPR"]].max(axis=1) > 1.2 * fit["budget"]]
    if len(off):
        print("⚠️ รอบที่ FPR บน Normal Test เกินงบมากกว่า 20% (ตรวจก่อนใช้สรุป):")
        print(off[["seed", "k", "budget", "held_out_attack", "RF_matched_ValFPR", "RF_matched_FPR",
                   "Hybrid_ValFPR", "Hybrid_FPR"]].to_string(index=False))
    print("\n=== รายคลาส ===")
    print(per_class.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"\n✅ บันทึก {RAW}, {SUMMARY}, {PER_CLASS}")


def main():
    ap = argparse.ArgumentParser(description="LOAO เทียบ RF กับ Hybrid ที่งบ FPR เท่ากัน")
    ap.add_argument("--ks", default="20,40")
    ap.add_argument("--seeds", default="42,1,2")
    ap.add_argument("--budgets", default="0.005,0.01,0.02")
    ap.add_argument("--summary", action="store_true", help="สรุปจากไฟล์ผลเดิมเท่านั้น")
    args = ap.parse_args()
    ks = [int(v) for v in args.ks.split(",")]
    seeds = [int(v) for v in args.seeds.split(",")]
    budgets = [float(v) for v in args.budgets.split(",")]

    raw = pd.read_csv(RAW) if os.path.exists(RAW) else pd.DataFrame()
    if args.summary:
        if raw.empty:
            raise SystemExit(f"❌ ไม่พบ {RAW}")
        report(raw)
        return

    files = sorted(os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")) \
        if os.path.isdir(DATA_DIR) else []
    if not files:
        raise SystemExit("❌ ไม่พบ CSV ใน data/")
    X, _, y_multi = split_features_labels(clean_data(load_cicids(files)))
    y = y_multi.to_numpy()
    attacks = [a for a in pd.unique(y) if a != BENIGN_LABEL]
    if max(ks) > X.shape[1]:
        raise SystemExit(f"❌ k ต้องไม่เกิน {X.shape[1]}")

    want = {(k, b) for k in ks for b in budgets}
    total, i = len(seeds) * len(attacks), 0
    for seed in seeds:
        for held_out in attacks:
            i += 1
            if not raw.empty:
                m = (raw["seed"] == seed) & (raw["held_out_attack"] == held_out)
                if want <= set(zip(raw.loc[m, "k"], raw.loc[m, "budget"])):
                    print(f"[{i}/{total}] seed={seed} {held_out}: มีผลแล้ว ข้าม")
                    continue
            print(f"\n[{i}/{total}] seed={seed} กันออก: {held_out}")
            t0 = time.perf_counter()
            new = pd.DataFrame(run_round(X, y, held_out, seed, ks, budgets))
            raw = pd.concat([raw, new], ignore_index=True).drop_duplicates(
                ["seed", "k", "budget", "held_out_attack"], keep="last")
            raw.to_csv(RAW + ".tmp", index=False)
            os.replace(RAW + ".tmp", RAW)     # เขียนให้เสร็จก่อนแล้วจึงแทนที่ กันไฟล์เสียถ้าหยุดกลางคัน
            print(f"  เสร็จใน {(time.perf_counter() - t0) / 60:.1f} นาที")
    report(raw)


if __name__ == "__main__":
    main()
