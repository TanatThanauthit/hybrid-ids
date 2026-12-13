"""
inspect_artifacts.py  --  สคริปต์อ่านอย่างเดียว (ไม่แก้ไข/ไม่เขียนไฟล์ใดๆ)

วิธีรัน (จากโฟลเดอร์หลัก D:\\hybrid-ids):
    python inspect_artifacts.py

พิมพ์โครงสร้างของไฟล์ใน models/ (rf_model, if_model, selected_features, test_split)
เพื่อใช้เขียนสคริปต์ตรวจ 100% confidence / data leakage ให้ตรงกับไฟล์จริง
"""
import os
import glob

import joblib
import numpy as np
import pandas as pd

try:
    from config import MODEL_DIR
except Exception:
    MODEL_DIR = "models"

MAX_DEPTH = 3


def describe(obj, indent=0, depth=0):
    pad = "  " * indent
    t = type(obj).__name__

    if isinstance(obj, pd.DataFrame):
        num = obj.select_dtypes(include=[np.number])
        n_inf = int(np.isinf(num.to_numpy(dtype="float64", na_value=np.nan)).sum()) if not num.empty else 0
        n_nan = int(obj.isna().sum().sum())
        print(f"{pad}DataFrame shape={obj.shape} NaN={n_nan} inf={n_inf}")
        cols = list(obj.columns)
        print(f"{pad}  columns({len(cols)}): {cols[:25]}{' ...' if len(cols) > 25 else ''}")
    elif isinstance(obj, pd.Series):
        print(f"{pad}Series name={obj.name!r} len={len(obj)} dtype={obj.dtype}")
        print(f"{pad}  value_counts: {obj.value_counts().head(20).to_dict()}")
    elif isinstance(obj, np.ndarray):
        print(f"{pad}ndarray shape={obj.shape} dtype={obj.dtype}")
        if obj.ndim == 1 and obj.size:
            u, c = np.unique(obj, return_counts=True)
            if len(u) <= 30:
                print(f"{pad}  unique: {dict(zip(u.tolist(), c.tolist()))}")
    elif isinstance(obj, dict):
        print(f"{pad}dict keys={list(obj.keys())[:30]}")
        if depth < MAX_DEPTH:
            for k, v in list(obj.items())[:30]:
                print(f"{pad}  [{k!r}]")
                describe(v, indent + 2, depth + 1)
    elif isinstance(obj, (list, tuple)):
        print(f"{pad}{t} len={len(obj)}")
        if obj and all(isinstance(x, str) for x in obj):
            print(f"{pad}  items: {list(obj)[:25]}{' ...' if len(obj) > 25 else ''}")
        elif depth < MAX_DEPTH:
            for i, v in enumerate(obj[:10]):
                print(f"{pad}  [{i}]")
                describe(v, indent + 2, depth + 1)
    elif hasattr(obj, "get_params") and hasattr(obj, "fit"):
        print(f"{pad}sklearn estimator: {t}")
        for attr in ("n_estimators", "contamination", "max_samples", "n_features_in_"):
            if hasattr(obj, attr):
                print(f"{pad}  {attr} = {getattr(obj, attr)}")
        if hasattr(obj, "classes_"):
            print(f"{pad}  classes_ = {list(obj.classes_)}")
        if hasattr(obj, "feature_names_in_"):
            names = list(obj.feature_names_in_)
            print(f"{pad}  feature_names_in_({len(names)}): {names}")
        if hasattr(obj, "feature_importances_") and hasattr(obj, "feature_names_in_"):
            imp = sorted(zip(obj.feature_names_in_, obj.feature_importances_), key=lambda x: -x[1])[:5]
            print(f"{pad}  top-5 importance: {[(n, round(float(v), 4)) for n, v in imp]}")
    else:
        print(f"{pad}{t}: {str(obj)[:200]}")


def main():
    print(f"MODEL_DIR = {os.path.abspath(MODEL_DIR)}\n")
    files = sorted(glob.glob(os.path.join(MODEL_DIR, "*")))
    if not files:
        print("ไม่พบไฟล์ใน models/")
        return
    for f in files:
        print("=" * 70)
        print(f"{os.path.basename(f)}  ({os.path.getsize(f):,} bytes)")
        ext = os.path.splitext(f)[1].lower()
        try:
            if ext in (".pkl", ".joblib"):
                describe(joblib.load(f), indent=1)
            elif ext == ".json":
                import json
                with open(f, encoding="utf-8") as fh:
                    describe(json.load(fh), indent=1)
            elif ext in (".txt", ".csv"):
                with open(f, encoding="utf-8", errors="replace") as fh:
                    head = [next(fh, "").rstrip() for _ in range(5)]
                print("  first lines:", head)
            else:
                print("  (ข้ามไฟล์ชนิดนี้)")
        except Exception as e:
            print(f"  โหลดไม่สำเร็จ: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
