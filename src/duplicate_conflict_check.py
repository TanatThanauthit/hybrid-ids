"""
src/duplicate_conflict_check.py -- ตรวจว่าแถวที่ซ้ำกันทุกฟีเจอร์มี "ป้ายคลาสขัดแย้งกัน" หรือไม่

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.duplicate_conflict_check

ต้องรันหลัง src/leakage_check.py (ใช้ฟังก์ชันร่วมกัน) ใช้เวลาใกล้เคียงกัน (โหลด CSV + split ซ้ำ)
อ่านอย่างเดียว: ไม่เทรนใหม่ ไม่แก้โมเดล/ฐานข้อมูล เขียนผลลงไฟล์เดียวคือ models/duplicate_conflict_check.json

คำถามที่ตอบ
  A. ใน Train: เวกเตอร์ฟีเจอร์เดียวกันถูกติดป้าย Attack/Normal ต่างกันกี่ตัว (และคู่คลาสไหนที่ขัดแย้งบ่อย)
  B. แถว Test ที่มีสำเนาใน Train: ป้ายของแถว Test ตรงกับป้ายของสำเนาใน Train หรือไม่
       - consistent   : สำเนาใน Train ทุกตัวมีป้าย Attack/Normal เหมือนแถว Test
       - mixed        : สำเนาใน Train มีทั้งสองป้าย
       - contradicting: สำเนาใน Train ทุกตัวมีป้ายตรงข้ามกับแถว Test
     แล้วดูว่า RF พลาดในกลุ่มไหน และเทียบกับ "ตัวทำนายแบบจำสำเนา" (โหวตข้างมากจาก Train) ว่า RF ต่างกันแค่ไหน
"""
import json
import os
import time

import joblib
import numpy as np
import pandas as pd

from config import MODEL_DIR
from src.leakage_check import bin_metrics, hash_rows, pct, regenerate_split, rf_scores


def main():
    t0 = time.time()
    report = {}

    print("โหลดโมเดลและ test_split.pkl ...")
    rf = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    rf.n_jobs = -1
    split = joblib.load(os.path.join(MODEL_DIR, "test_split.pkl"))
    features = list(rf.feature_names_in_)
    X_te = split["X"][features]
    y_te = split["y_bin"].to_numpy().astype(int)
    pred_te, _p = rf_scores(rf, X_te)

    print("โหลดและ split ซ้ำ (ใช้เวลาสักพัก) ...")
    X_tr, y_tr, ym_tr, X_te2, _ = regenerate_split()
    same = (X_te2.index.equals(split["X"].index)
            and bool(np.allclose(X_te2[features].iloc[:1000].to_numpy(dtype="float64"),
                                 X_te.iloc[:1000].to_numpy(dtype="float64"),
                                 rtol=1e-9, atol=0.0, equal_nan=True)))
    if not same:
        print("⚠️ split ที่สร้างซ้ำไม่ตรงกับ test_split.pkl — หยุดการตรวจ")
        return
    print("✅ split ตรงกับ test_split.pkl")

    h_tr = hash_rows(X_tr, features)
    h_te = hash_rows(X_te, features)
    tr = pd.DataFrame({"h": h_tr, "yb": y_tr.to_numpy().astype(int), "ym": ym_tr.to_numpy()})
    g = tr.groupby("h").agg(n=("yb", "size"), n_attack=("yb", "sum"), n_lab=("ym", "nunique"))

    # ---------------- A. ความขัดแย้งภายใน Train ----------------
    dup_g = g[g["n"] > 1]
    conf_bin = dup_g[(dup_g["n_attack"] > 0) & (dup_g["n_attack"] < dup_g["n"])]
    conf_multi = dup_g[dup_g["n_lab"] > 1]
    report["train"] = {
        "rows": int(len(tr)),
        "unique_vectors": int(len(g)),
        "vectors_appearing_more_than_once": int(len(dup_g)),
        "vectors_conflicting_attack_vs_normal": int(len(conf_bin)),
        "rows_in_conflicting_attack_vs_normal_vectors": int(conf_bin["n"].sum()),
        "rows_in_conflicting_attack_vs_normal_share": float(conf_bin["n"].sum() / len(tr)),
        "vectors_conflicting_any_class": int(len(conf_multi)),
    }
    a = report["train"]
    print("\n[A] ความขัดแย้งของป้ายภายใน Train")
    print(f"  เวกเตอร์ฟีเจอร์ไม่ซ้ำ {a['unique_vectors']:,} จาก {a['rows']:,} แถว | ปรากฏมากกว่า 1 ครั้ง {a['vectors_appearing_more_than_once']:,}")
    print(f"  ติดป้าย Attack กับ Normal ปนกัน: {a['vectors_conflicting_attack_vs_normal']:,} เวกเตอร์ "
          f"({a['rows_in_conflicting_attack_vs_normal_vectors']:,} แถว = {pct(a['rows_in_conflicting_attack_vs_normal_share'])} ของ Train)")
    print(f"  ติดป้ายต่างคลาสกัน (รวมระหว่างชนิดโจมตี): {a['vectors_conflicting_any_class']:,} เวกเตอร์")
    if len(conf_multi):
        sub = tr[tr["h"].isin(conf_multi.index)]
        sets = sub.groupby("h")["ym"].agg(lambda s: " | ".join(sorted(set(s))))
        pairs = sets.value_counts().head(8)
        report["train"]["top_conflicting_label_sets"] = {k: int(v) for k, v in pairs.items()}
        print("  ชุดป้ายที่ขัดแย้งบ่อยที่สุด (จำนวนเวกเตอร์):")
        for k, v in pairs.items():
            print(f"    {v:>7,}  {k}")

    # ---------------- B. แถว Test ที่มีสำเนาใน Train ----------------
    te = pd.DataFrame({"h": h_te, "y": y_te, "pred": pred_te})
    te = te.join(g[["n", "n_attack"]], on="h")
    dup = te[te["n"].notna()].copy()
    dup["p_attack_train"] = dup["n_attack"] / dup["n"]
    y = dup["y"].to_numpy()
    p = dup["p_attack_train"].to_numpy()
    cat = np.select(
        [((y == 1) & (p == 1)) | ((y == 0) & (p == 0)),
         ((y == 1) & (p == 0)) | ((y == 0) & (p == 1))],
        ["consistent", "contradicting"], default="mixed")
    dup["cat"] = cat

    n_err_all = int((te["y"] != te["pred"]).sum())
    n_err_dup = int((dup["y"] != dup["pred"]).sum())
    report["test_duplicates"] = {
        "rows": int(len(dup)),
        "rf_errors_total_in_test": n_err_all,
        "rf_errors_on_duplicated_rows": n_err_dup,
        "rf_errors_on_duplicated_rows_share": float(n_err_dup / n_err_all) if n_err_all else None,
        "by_category": {},
    }
    print(f"\n[B] แถว Test ที่มีสำเนาใน Train: {len(dup):,} แถว")
    print(f"  ข้อผิดพลาดของ RF ทั้ง Test {n_err_all:,} | อยู่บนแถวที่ซ้ำ {n_err_dup:,} ({pct(report['test_duplicates']['rf_errors_on_duplicated_rows_share'])})")
    print(f"  {'กลุ่ม':<14}{'แถว':>9}{'RF ผิด':>9}{'  RF Recall':>12}{'  RF FPR':>10}")
    for c in ("consistent", "mixed", "contradicting"):
        sub = dup[dup["cat"] == c]
        if sub.empty:
            continue
        m = bin_metrics(sub["y"], sub["pred"])
        n_err = int((sub["y"] != sub["pred"]).sum())
        report["test_duplicates"]["by_category"][c] = {"rows": int(len(sub)), "rf_errors": n_err, "rf_metrics": m}
        print(f"  {c:<14}{len(sub):>9,}{n_err:>9,}{pct(m['recall']):>12}{pct(m['fpr']):>10}")

    # ตัวทำนายแบบ "จำสำเนา" (โหวตข้างมากจาก Train) เทียบกับ RF บนแถวซ้ำชุดเดียวกัน
    oracle_pred = (dup["p_attack_train"].to_numpy() >= 0.5).astype(int)
    m_or = bin_metrics(dup["y"], oracle_pred)
    m_rf = bin_metrics(dup["y"], dup["pred"])
    report["test_duplicates"]["lookup_majority_vote"] = m_or
    report["test_duplicates"]["rf_on_same_rows"] = m_rf
    print("\n  เทียบบนแถวซ้ำชุดเดียวกัน (Recall / FPR / Accuracy):")
    print(f"    RF                       {pct(m_rf['recall'])} / {pct(m_rf['fpr'])} / {pct(m_rf['accuracy'])}")
    print(f"    จำสำเนา (โหวตข้างมาก)    {pct(m_or['recall'])} / {pct(m_or['fpr'])} / {pct(m_or['accuracy'])}")

    out_path = os.path.join(MODEL_DIR, "duplicate_conflict_check.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n✅ บันทึก {out_path} (ใช้เวลา {time.time() - t0:.0f} วินาที)")
    print("หมายเหตุ: 'จำสำเนา' เป็นเส้นอ้างอิงว่าการจำป้ายจาก Train ทำได้ดีแค่ไหน ไม่ใช่โมเดลที่ใช้งานจริง")


if __name__ == "__main__":
    main()
