"""
src/feature_conflict_compare.py -- เทียบความขัดแย้งของป้ายคลาสระหว่าง "ฟีเจอร์ทั้งหมด" กับ "ฟีเจอร์ที่เลือก 20 ตัว"

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.feature_conflict_compare

คำถาม: เวกเตอร์ที่ป้ายขัดแย้งกัน (Attack vs Normal) เกิดจากการลดฟีเจอร์เหลือ 20 ตัว
        หรือยังขัดแย้งแม้ใช้ฟีเจอร์ครบ (ซึ่งชี้ไปที่ความคลาดเคลื่อนของป้าย/การสร้าง flow ในชุดข้อมูลเอง)

อ่านอย่างเดียว: ไม่เทรนใหม่ ไม่แก้โมเดล/ฐานข้อมูล ใช้ split ชุดเดียวกับ main_train.py
เขียนผลลงไฟล์เดียวคือ models/feature_conflict_compare.json

ข้อควรระวังในการอ่านผล: ฟีเจอร์ครบจะมีเวกเตอร์ซ้ำน้อยลงอยู่แล้ว จึงควรเทียบ "จำนวนเวกเตอร์ขัดแย้ง" และ
"สัดส่วนต่อเวกเตอร์ที่ซ้ำ" ควบคู่กัน ไม่ใช่ดูตัวเลขเดียว
"""
import json
import os
import time

import joblib
import numpy as np
import pandas as pd

from config import MODEL_DIR
from src.leakage_check import hash_rows, pct, regenerate_split


def analyze(name, X_tr, y_tr, ym_tr, X_te, y_te, feats):
    h_tr = hash_rows(X_tr, feats)
    h_te = hash_rows(X_te, feats)
    tr = pd.DataFrame({"h": h_tr, "yb": y_tr.to_numpy().astype(int)})
    g = tr.groupby("h").agg(n=("yb", "size"), n_attack=("yb", "sum"))
    dup_g = g[g["n"] > 1]
    conf = dup_g[(dup_g["n_attack"] > 0) & (dup_g["n_attack"] < dup_g["n"])]

    te = pd.DataFrame({"h": h_te, "y": y_te}).join(g, on="h")
    d = te[te["n"].notna()]
    p = (d["n_attack"] / d["n"]).to_numpy()
    y = d["y"].to_numpy()
    contradicting = int((((y == 1) & (p == 0)) | ((y == 0) & (p == 1))).sum())
    mixed = int(((p > 0) & (p < 1)).sum())

    out = {
        "n_features": len(feats),
        "train_rows": int(len(tr)),
        "unique_vectors": int(len(g)),
        "vectors_appearing_more_than_once": int(len(dup_g)),
        "vectors_conflicting_attack_vs_normal": int(len(conf)),
        "conflicting_share_of_repeated_vectors": float(len(conf) / len(dup_g)) if len(dup_g) else None,
        "rows_in_conflicting_vectors": int(conf["n"].sum()),
        "rows_in_conflicting_vectors_share": float(conf["n"].sum() / len(tr)),
        "test_rows_with_copy_in_train": int(len(d)),
        "test_rows_with_copy_in_train_share": float(len(d) / len(te)),
        "test_rows_copy_mixed": mixed,
        "test_rows_copy_contradicting": contradicting,
    }
    if len(conf):
        sub = pd.DataFrame({"h": h_tr, "ym": ym_tr.to_numpy()})
        sub = sub[sub["h"].isin(conf.index)]
        sets = sub.groupby("h")["ym"].agg(lambda s: " | ".join(sorted(set(s))))
        out["top_conflicting_label_sets"] = {k: int(v) for k, v in sets.value_counts().head(6).items()}

    print(f"\n[{name}] {out['n_features']} ฟีเจอร์")
    print(f"  เวกเตอร์ไม่ซ้ำ {out['unique_vectors']:,} จาก {out['train_rows']:,} แถว | ปรากฏซ้ำ {out['vectors_appearing_more_than_once']:,}")
    print(f"  เวกเตอร์ป้ายขัดแย้ง (Attack vs Normal): {out['vectors_conflicting_attack_vs_normal']:,} "
          f"({out['rows_in_conflicting_vectors']:,} แถว = {pct(out['rows_in_conflicting_vectors_share'])} ของ Train)"
          f" | = {pct(out['conflicting_share_of_repeated_vectors'])} ของเวกเตอร์ที่ซ้ำ")
    print(f"  แถว Test ที่มีสำเนาใน Train {out['test_rows_with_copy_in_train']:,} ({pct(out['test_rows_with_copy_in_train_share'])})"
          f" | mixed {mixed:,} | contradicting {contradicting:,}")
    if "top_conflicting_label_sets" in out:
        print("  ชุดป้ายที่ขัดแย้งบ่อย:", out["top_conflicting_label_sets"])
    return out


def main():
    t0 = time.time()
    selected = list(joblib.load(os.path.join(MODEL_DIR, "selected_features.pkl")))
    print("โหลดและ split ซ้ำ (ใช้เวลาสักพัก) ...")
    X_tr, y_tr, ym_tr, X_te, y_te = regenerate_split()
    all_feats = list(X_tr.columns)
    missing = [f for f in selected if f not in all_feats]
    if missing:
        print(f"⚠️ ฟีเจอร์ที่เลือกไม่พบในข้อมูลที่โหลดซ้ำ: {missing[:5]} — หยุดการตรวจ")
        return
    y_te = y_te.to_numpy().astype(int)

    report = {
        "selected": analyze("ฟีเจอร์ที่เลือก", X_tr, y_tr, ym_tr, X_te, y_te, selected),
        "all_features": analyze("ฟีเจอร์ทั้งหมด", X_tr, y_tr, ym_tr, X_te, y_te, all_feats),
    }

    out_path = os.path.join(MODEL_DIR, "feature_conflict_compare.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n✅ บันทึก {out_path} (ใช้เวลา {time.time() - t0:.0f} วินาที)")


if __name__ == "__main__":
    main()
