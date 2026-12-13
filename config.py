import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
MODEL_DIR = os.path.join(BASE_DIR, "models")
# ฐานข้อมูลเดียวของระบบ (Web Dashboard + ผลการเทรน) — เปลี่ยน path ได้ด้วยตัวแปรสภาพแวดล้อม NIDS_DB_PATH
DB_PATH = os.path.abspath(os.environ.get("NIDS_DB_PATH", os.path.join(BASE_DIR, "nids.db")))

os.makedirs(MODEL_DIR, exist_ok=True)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

# --- Feature Leakage ---
LEAKAGE_FEATURES = [
    "Flow ID", "Source IP", "Destination IP", "Source Port",
    "Destination Port", "Timestamp", "Protocol",
    "Fwd Header Length.1",
]

# --- Hyperparameters ---
RF_PARAMS = {
    "n_estimators": 100,
    "max_features": "sqrt",
    "criterion": "gini",
    "random_state": 42,
    "n_jobs": -1,
}
IF_PARAMS = {
    "n_estimators": 100,
    "max_samples": "auto",
    "max_features": 1.0,
    "random_state": 42,
    "n_jobs": -1,
}

# --- Risk Score (ตามรายงาน: 10/60/90) ---
RISK_LOW = 10
RISK_MEDIUM = 60
RISK_HIGH = 90

# --- Top-K Features ---
TOP_K_FEATURES = 20

# --- SMOTE (ใช้เฉพาะ Train set) ---
# คลาสที่มีตัวอย่างน้อยกว่าค่านี้จะถูกเพิ่มด้วย SMOTE จนถึงค่านี้ (ปรับได้ตามที่กำหนดในรายงาน)
SMOTE_TARGET_PER_CLASS = 5000

# --- Isolation Forest: เลือกค่า contamination จาก Validation set ---
# เกณฑ์: เลือกค่าที่ "มากที่สุด" ในกริดที่ Hybrid FPR (RF + IF รวมกัน) บน Validation ไม่เกิน IF_FPR_BUDGET
# (Detection ไม่ลดลงเมื่อ contamination เพิ่ม จึงได้ Detection สูงสุดภายใต้งบ False Alarm)
IF_FPR_BUDGET = 0.01   # เพดาน Hybrid FPR = 1% (ปรับตามที่กำหนดในรายงาน)
IF_CONTAMINATION_GRID = [0.001, 0.002, 0.003, 0.004, 0.005, 0.006, 0.007, 0.008, 0.009, 0.010,
                         0.015, 0.020, 0.030, 0.050, 0.100]