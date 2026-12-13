import os
import joblib
from sklearn.model_selection import train_test_split
from src.preprocessing import load_cicids, clean_data, split_features_labels
from config import DATA_DIR, MODEL_DIR


def get_splits(check_saved=True):
    """
    สร้าง Train/Validation/Test ซ้ำด้วยขั้นตอนและพารามิเตอร์เดียวกับ main_train.py ทุกประการ
    (clean_data -> 60:20:20 Stratified, random_state=42) สำหรับสคริปต์ที่ต้องใช้ข้อมูลเทรน/Validation
    check_saved=True: ตรวจว่า Test ตรงกับ test_split.pkl ที่ main_train.py บันทึกไว้ — กัน pipeline คลาดเคลื่อน
    หมายเหตุ: ถ้าแก้ขั้นตอนใน main_train.py ต้องแก้ที่นี่ให้ตรงกัน
    Returns: dict ของ X_tr, y_tr, ym_tr, X_val, y_val, ym_val, X_te, y_te, ym_te (ฟีเจอร์ทั้งหมดก่อนคัดเลือก)
    """
    files = [os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")]
    if not files:
        raise SystemExit("❌ ไม่พบ CSV ใน data/")
    df = clean_data(load_cicids(files))
    X, y_bin, y_multi = split_features_labels(df)
    X_tr, X_temp, y_tr, y_temp, ym_tr, ym_temp = train_test_split(
        X, y_bin, y_multi, test_size=0.4, random_state=42, stratify=y_multi
    )
    X_val, X_te, y_val, y_te, ym_val, ym_te = train_test_split(
        X_temp, y_temp, ym_temp, test_size=0.5, random_state=42, stratify=ym_temp
    )
    if check_saved:
        path = os.path.join(MODEL_DIR, "test_split.pkl")
        if not os.path.exists(path):
            raise SystemExit("❌ ไม่พบ test_split.pkl — กรุณารัน main_train.py ก่อน")
        if set(joblib.load(path)["X"].index) != set(X_te.index):
            raise SystemExit("❌ Test set ที่สร้างซ้ำไม่ตรงกับ test_split.pkl — ข้อมูลหรือขั้นตอนต่างจากตอนเทรน กรุณารัน main_train.py ใหม่")
    return {"X_tr": X_tr, "y_tr": y_tr, "ym_tr": ym_tr, "X_val": X_val, "y_val": y_val, "ym_val": ym_val,
            "X_te": X_te, "y_te": y_te, "ym_te": ym_te}
