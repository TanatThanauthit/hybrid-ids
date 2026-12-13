import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from config import LEAKAGE_FEATURES

LABEL_COL = "Label"

def load_cicids(data_paths: list) -> pd.DataFrame:
    dfs = []
    for p in data_paths:
        df = pd.read_csv(p, low_memory=False, encoding="latin-1")
        df.columns = df.columns.str.strip()
        dfs.append(df)
    df = pd.concat(dfs, ignore_index=True)
    return df

def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    # 1. Drop Leakage
    drop_cols = [c for c in LEAKAGE_FEATURES if c in df.columns]
    df = df.drop(columns=drop_cols)
    
    # 2. แทน inf และลบ NaN
    df = df.replace([np.inf, -np.inf], np.nan)
    df = df.dropna()
    
    # 3. จัดการ Label (ลบ whitespace + อักขระเพี้ยน)
    df[LABEL_COL] = df[LABEL_COL].astype(str).str.strip()
    df[LABEL_COL] = df[LABEL_COL].str.replace('ï¿½', '-', regex=False)
    df[LABEL_COL] = df[LABEL_COL].str.replace('–', '-', regex=False)
    df = df[df[LABEL_COL] != "Label"]
    
    # 4. ลบแถวซ้ำ (CICIDS2017 มีข้อมูลซ้ำจำนวนมาก)
    df = df.drop_duplicates()
    
    # 5. สร้าง Binary label
    df["is_attack"] = (df[LABEL_COL] != "BENIGN").astype(int)
    return df

def split_features_labels(df: pd.DataFrame):
    y_multi = df[LABEL_COL].copy()
    y_bin = df["is_attack"].copy()
    X = df.drop(columns=[LABEL_COL, "is_attack"], errors="ignore")
    X = X.select_dtypes(include=[np.number])
    return X, y_bin, y_multi