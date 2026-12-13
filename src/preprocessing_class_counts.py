"""
src/preprocessing_class_counts.py -- ตารางจำนวนแถวต่อคลาสในแต่ละขั้นตอนการเตรียมข้อมูล (สำหรับลงรายงาน)

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.preprocessing_class_counts

ผลลัพธ์: พิมพ์ตารางในเทอร์มินัล และบันทึก models/preprocessing_class_counts.csv (เปิดใน Excel ได้)
คอลัมน์: ดิบ -> หลังลบ NaN/inf -> หลังลบแถวซ้ำ -> Train / Val / Test

หลักการ: สคริปต์นี้ "จำลอง" ขั้นตอนใน clean_data ทีละขั้นเพื่อนับ แล้วตรวจย้อนกลับว่าผลสุดท้ายตรงกับที่
clean_data ให้จริง และ split ตรงกับ test_split.pkl ถ้าไม่ตรงจะแจ้งเตือน (ตัวเลขในตารางจึงเชื่อถือได้เมื่อไม่มีคำเตือน)
อ่านอย่างเดียว: ไม่แก้ข้อมูล ไม่เทรนโมเดล
"""
import os
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from config import DATA_DIR, LEAKAGE_FEATURES, MODEL_DIR
from src.preprocessing import LABEL_COL, clean_data, load_cicids, split_features_labels

# ต้องตรงกับขั้นตอนที่ 3 ใน clean_data (ใช้ unicode escape เพื่อไม่ให้ตัวอักษรเพี้ยนเมื่อคัดลอกไฟล์)
BAD_CHARS = "\u00ef\u00bf\u00bd"   # 'ï¿½' (ตัวอักษรเพี้ยนจากการอ่านไฟล์ latin-1)
EN_DASH = "\u2013"


def tidy_label(s: pd.Series) -> pd.Series:
    return (s.astype(str).str.strip()
             .str.replace(BAD_CHARS, "-", regex=False)
             .str.replace(EN_DASH, "-", regex=False))


def main():
    t0 = time.time()
    files = [os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")]
    if not files:
        print("❌ ไม่พบ CSV ใน data/")
        return
    print(f"โหลด {len(files)} ไฟล์ ...")
    df = load_cicids(files)

    # ---- นับทีละขั้น (ลำดับเดียวกับ clean_data) ----
    lab_raw = tidy_label(df[LABEL_COL])
    raw_counts = lab_raw[lab_raw != "Label"].value_counts()      # ไม่นับแถวหัวตารางที่ปนมา

    d = df.drop(columns=[c for c in LEAKAGE_FEATURES if c in df.columns])
    d = d.replace([np.inf, -np.inf], np.nan).dropna()
    d[LABEL_COL] = tidy_label(d[LABEL_COL])
    d = d[d[LABEL_COL] != "Label"]
    nan_counts = d[LABEL_COL].value_counts()
    d = d.drop_duplicates()
    dedup_counts = d[LABEL_COL].value_counts()
    del d, lab_raw

    # ---- ตรวจย้อนกลับกับ clean_data จริง ----
    print("ตรวจย้อนกลับกับ clean_data ...")
    final = clean_data(df)
    del df
    chk = final[LABEL_COL].value_counts()
    same_clean = chk.sort_index().equals(dedup_counts.reindex(chk.index).sort_index()) and int(chk.sum()) == int(dedup_counts.sum())
    print("  ✅ จำนวนแถวต่อคลาสตรงกับ clean_data" if same_clean else "  ⚠️ ไม่ตรงกับ clean_data — ตัวเลขในตารางอาจคลาดเคลื่อน")

    # ---- split 60:20:20 เหมือน main_train.py (ผลของ train_test_split ขึ้นกับจำนวนแถวและ stratify เท่านั้น) ----
    _X, _yb, y_multi = split_features_labels(final)
    ym = y_multi.to_numpy()
    idx = np.arange(len(ym))
    tr_idx, tmp_idx = train_test_split(idx, test_size=0.4, random_state=42, stratify=ym)
    va_idx, te_idx = train_test_split(tmp_idx, test_size=0.5, random_state=42, stratify=ym[tmp_idx])
    tr_c = pd.Series(ym[tr_idx]).value_counts()
    va_c = pd.Series(ym[va_idx]).value_counts()
    te_c = pd.Series(ym[te_idx]).value_counts()

    saved_path = os.path.join(MODEL_DIR, "test_split.pkl")
    if os.path.exists(saved_path):
        saved = joblib.load(saved_path)["y_multi"].value_counts()
        ok = te_c.sort_index().equals(saved.reindex(te_c.index).sort_index()) and int(te_c.sum()) == int(saved.sum())
        print("  ✅ จำนวน Test ต่อคลาสตรงกับ test_split.pkl" if ok else "  ⚠️ จำนวน Test ไม่ตรงกับ test_split.pkl")

    # ---- รวมเป็นตาราง ----
    classes = list(raw_counts.index)
    tab = pd.DataFrame({
        "Class": classes,
        "Raw": raw_counts.reindex(classes).fillna(0).astype(int).to_numpy(),
        "AfterNaN": nan_counts.reindex(classes).fillna(0).astype(int).to_numpy(),
        "AfterDedup": dedup_counts.reindex(classes).fillna(0).astype(int).to_numpy(),
        "Train": tr_c.reindex(classes).fillna(0).astype(int).to_numpy(),
        "Val": va_c.reindex(classes).fillna(0).astype(int).to_numpy(),
        "Test": te_c.reindex(classes).fillna(0).astype(int).to_numpy(),
    })
    tab.insert(3, "RemovedNaN", tab["Raw"] - tab["AfterNaN"])
    tab.insert(5, "RemovedDup", tab["AfterNaN"] - tab["AfterDedup"])
    tab.insert(7, "Kept%", np.where(tab["Raw"] > 0, tab["AfterDedup"] / tab["Raw"] * 100, np.nan).round(2))
    total = {"Class": "รวม"}
    for c in ("Raw", "AfterNaN", "AfterDedup", "RemovedNaN", "RemovedDup", "Train", "Val", "Test"):
        total[c] = int(tab[c].sum())
    total["Kept%"] = round(total["AfterDedup"] / total["Raw"] * 100, 2) if total["Raw"] else np.nan
    tab = pd.concat([tab, pd.DataFrame([total])], ignore_index=True)
    tab = tab[["Class", "Raw", "RemovedNaN", "AfterNaN", "RemovedDup", "AfterDedup", "Kept%", "Train", "Val", "Test"]]

    pd.set_option("display.width", 250)
    print("\n" + tab.to_string(index=False, formatters={
        c: "{:,}".format for c in ("Raw", "AfterNaN", "AfterDedup", "RemovedNaN", "RemovedDup", "Train", "Val", "Test")}))

    out = os.path.join(MODEL_DIR, "preprocessing_class_counts.csv")
    tab.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\n✅ บันทึก {out} (ใช้เวลา {time.time() - t0:.0f} วินาที)")
    print("หมายเหตุ: Raw ไม่นับแถวหัวตารางที่ปนอยู่ในไฟล์ CSV (ป้ายคลาส 'Label')")


if __name__ == "__main__":
    main()
