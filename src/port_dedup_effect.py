"""
src/port_dedup_effect.py -- ตรวจว่าการลบแถวซ้ำที่ทำหลังตัด "Destination Port" ทำให้แต่ละคลาส (โดยเฉพาะ PortScan) หายไปเท่าไร
                           เพราะพอร์ตปลายทางเป็นตัวแยก flow เหล่านั้นหรือไม่

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python -m src.port_dedup_effect

ทำอะไร: นับแถวไม่ซ้ำต่อคลาส 2 แบบ บนข้อมูลที่ผ่านการลบ NaN/inf เหมือนกัน
    - แบบปัจจุบัน : ตัดคอลัมน์ใน LEAKAGE_FEATURES ทั้งหมด (รวม Destination Port) แล้วลบแถวซ้ำ  (= ผลของ clean_data)
    - แบบเทียบ    : ตัด LEAKAGE_FEATURES ยกเว้น Destination Port แล้วลบแถวซ้ำ
    ส่วนต่างของสองแบบ = แถวที่ซ้ำกันทุกฟีเจอร์ แต่ต่างกันที่พอร์ตปลายทาง

ผลลัพธ์: พิมพ์ตาราง + สรุป PortScan และบันทึก models/port_dedup_effect.csv
อ่านอย่างเดียว: ไม่แก้ข้อมูล ไม่เทรนโมเดล ไม่เปลี่ยนขั้นตอนของ clean_data
หมายเหตุ: แบบเทียบเป็นการวิเคราะห์เท่านั้น ห้ามนำฟีเจอร์พอร์ตกลับไปใช้ในโมเดล (เสี่ยง leakage ตามที่ตัดไว้ใน config)
"""
import os
import time

import numpy as np
import pandas as pd

from config import DATA_DIR, LEAKAGE_FEATURES, MODEL_DIR
from src.preprocessing import LABEL_COL, clean_data, load_cicids

PORT_COL = "Destination Port"
BAD_CHARS = "\u00ef\u00bf\u00bd"   # 'ï¿½'
EN_DASH = "\u2013"


def tidy_label(s: pd.Series) -> pd.Series:
    return (s.astype(str).str.strip()
             .str.replace(BAD_CHARS, "-", regex=False)
             .str.replace(EN_DASH, "-", regex=False))


def drop_na_inf(d: pd.DataFrame) -> pd.DataFrame:
    return d.replace([np.inf, -np.inf], np.nan).dropna()


def main():
    t0 = time.time()
    files = [os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")]
    if not files:
        print("❌ ไม่พบ CSV ใน data/")
        return
    print(f"โหลด {len(files)} ไฟล์ ...")
    df = load_cicids(files)
    df[LABEL_COL] = tidy_label(df[LABEL_COL])
    df = df[df[LABEL_COL] != "Label"]

    if PORT_COL not in df.columns:
        print(f"❌ ไม่พบคอลัมน์ {PORT_COL} ในข้อมูล")
        return
    if PORT_COL not in LEAKAGE_FEATURES:
        print(f"⚠️ {PORT_COL} ไม่อยู่ใน LEAKAGE_FEATURES ของ config.py — ผลเทียบอาจไม่มีความหมาย")
    base_drop = [c for c in LEAKAGE_FEATURES if c in df.columns]

    # ---- แบบปัจจุบัน (ตัดพอร์ต) ----
    dB = drop_na_inf(df.drop(columns=base_drop))
    n_rows = dB[LABEL_COL].value_counts()
    u_noport = dB.drop_duplicates()[LABEL_COL].value_counts()
    del dB

    # ตรวจย้อนกลับกับ clean_data จริง
    chk = clean_data(df)[LABEL_COL].value_counts()
    same = chk.sort_index().equals(u_noport.reindex(chk.index).sort_index())
    print("  ✅ แบบปัจจุบันตรงกับ clean_data" if same else "  ⚠️ แบบปัจจุบันไม่ตรงกับ clean_data — อย่าใช้ตัวเลขนี้")

    # ---- แบบเทียบ (เก็บพอร์ตไว้) ----
    dA = drop_na_inf(df.drop(columns=[c for c in base_drop if c != PORT_COL]))
    del df
    u_port = dA.drop_duplicates()[LABEL_COL].value_counts()
    n_ports = dA.groupby(LABEL_COL)[PORT_COL].nunique()

    classes = list(n_rows.index)
    tab = pd.DataFrame({
        "Class": classes,
        "AfterNaN": n_rows.reindex(classes).fillna(0).astype(int).to_numpy(),
        "Unique_noPort": u_noport.reindex(classes).fillna(0).astype(int).to_numpy(),
        "Unique_withPort": u_port.reindex(classes).fillna(0).astype(int).to_numpy(),
        "DistinctPorts": n_ports.reindex(classes).fillna(0).astype(int).to_numpy(),
    })
    removed = tab["AfterNaN"] - tab["Unique_noPort"]
    diff = tab["Unique_withPort"] - tab["Unique_noPort"]
    tab["Removed_noPort"] = removed
    tab["PortExplains%"] = np.where(removed > 0, diff / removed * 100, np.nan).round(2)
    pd.set_option("display.width", 250)
    fmt = {c: "{:,}".format for c in ("AfterNaN", "Unique_noPort", "Unique_withPort", "DistinctPorts", "Removed_noPort")}
    print("\n" + tab.to_string(index=False, formatters=fmt))
    print("\nPortExplains% = สัดส่วนของแถวที่ถูกลบ ซึ่งเป็นแถวที่ต่างกันเฉพาะพอร์ตปลายทาง")

    # ---- สรุป PortScan ----
    if "PortScan" in classes:
        ps = dA[dA[LABEL_COL] == "PortScan"]
        feats = ps.drop(columns=[LABEL_COL, PORT_COL])
        h = pd.util.hash_pandas_object(feats, index=False).to_numpy()
        per_vec = pd.DataFrame({"h": h, "p": ps[PORT_COL].to_numpy()}).groupby("h")["p"].nunique()
        print("\nสรุป PortScan")
        print(f"  แถว {len(ps):,} | เวกเตอร์ไม่ซ้ำ (ไม่รวมพอร์ต) {len(per_vec):,} | พอร์ตปลายทางที่ต่างกัน {ps[PORT_COL].nunique():,}")
        print(f"  จำนวนพอร์ตต่อเวกเตอร์: มัธยฐาน {per_vec.median():.0f} | เฉลี่ย {per_vec.mean():.2f} | สูงสุด {int(per_vec.max()):,}")
        top = ps[PORT_COL].value_counts().head(5)
        print("  พอร์ตที่พบมากสุด:", {int(k): int(v) for k, v in top.items()})

    out = os.path.join(MODEL_DIR, "port_dedup_effect.csv")
    tab.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\n✅ บันทึก {out} (ใช้เวลา {time.time() - t0:.0f} วินาที)")


if __name__ == "__main__":
    main()
