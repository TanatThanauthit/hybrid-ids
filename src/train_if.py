import joblib, os, json
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from config import IF_PARAMS, MODEL_DIR, IF_CONTAMINATION_GRID, IF_FPR_BUDGET
from src.evaluation import compute_metrics

CONTAMINATION_FILE = "if_contamination.json"

def train_if(X_train_normal, contamination=0.1, save=False):
    """
    ฝึก Isolation Forest (เฉพาะ Normal)
    - save=True: บันทึกโมเดล (ใช้ตอนเทรนจริง)
    - save=False: ไม่บันทึก (ใช้ใน LOAO ไม่ให้ทับโมเดลจริง)
    """
    params = {**IF_PARAMS, "contamination": contamination}
    model = IsolationForest(**params)
    model.fit(X_train_normal)
    
    if save:
        joblib.dump(model, os.path.join(MODEL_DIR, "if_model.pkl"))
        print(f"✅ บันทึก Isolation Forest ที่ {os.path.join(MODEL_DIR, 'if_model.pkl')}")
    else:
        print(f"🔸 ฝึก Isolation Forest ชั่วคราว (ไม่บันทึกทับโมเดลจริง)")
    
    return model

def evaluate_if(model, X, y_bin):
    scores = -model.score_samples(X)
    pred = (model.predict(X) == -1).astype(int)
    return pred, scores


def tune_contamination(X_train_normal, X_val, rf_val_pred, y_val, grid=None, fpr_budget=None, save=True):
    """
    เลือกค่า contamination ของ IF จาก Validation set (ไม่ใช้ Test set)
    เกณฑ์: ค่าที่มากที่สุดในกริดที่ Hybrid FPR (RF -> IF) บน Validation ไม่เกิน fpr_budget
    เหตุผล: ยิ่ง contamination มาก IF ยิ่งจับ Attack ได้มากขึ้น (Detection ไม่ลดลง) แต่ False Alarm ก็เพิ่มตาม
            จึงเลือกค่าที่ใหญ่ที่สุดที่ยังอยู่ในงบ False Alarm
    - contamination มีผลแค่การกำหนดเกณฑ์ตัดสิน (offset) ไม่กระทบโครงสร้างต้นไม้ จึงฝึก IF ครั้งเดียว
      แล้วคำนวณเกณฑ์ของแต่ละค่าจากคะแนนของข้อมูลฝึก ซึ่งให้ผลเท่ากับการฝึกใหม่ด้วยค่านั้นทุกประการ
    - rf_val_pred: ผล Attack(1)/Normal(0) ของ RF บน Validation set, y_val: ป้ายจริง (0/1)
    Returns: (ค่าที่เลือก, ตารางผลของทุกค่าในกริด)
    """
    grid = sorted(grid or IF_CONTAMINATION_GRID)
    budget = IF_FPR_BUDGET if fpr_budget is None else fpr_budget
    base = train_if(X_train_normal, contamination=grid[0], save=False)
    train_scores = base.score_samples(X_train_normal)
    val_scores = base.score_samples(X_val)

    rows = []
    for c in grid:
        offset = np.percentile(train_scores, 100.0 * c)
        if_val = (val_scores < offset).astype(int)
        hybrid = np.where(rf_val_pred == 1, 1, if_val)
        m = compute_metrics(y_val, hybrid)
        rescued = (rf_val_pred == 0) & (if_val == 1)   # RF ว่า Normal แต่ IF จับได้
        rows.append({
            "contamination": c, "Precision": m["Precision"], "Recall": m["Recall"],
            "F1": m["F1"], "FPR": m["FPR"],
            "IF_added_TP": int((y_val[rescued] == 1).sum()),
            "IF_added_FP": int((y_val[rescued] == 0).sum()),
            "Within_Budget": bool(m["FPR"] <= budget),
        })
    table = pd.DataFrame(rows)

    ok = table[table["Within_Budget"]]
    if ok.empty:
        best = float(grid[0])
        print(f"⚠️ แม้ contamination ต่ำสุด ({best}) Hybrid FPR ยังเกินงบ {budget:.2%} (RF เองมี FPR สูงอยู่แล้ว) — เลือกค่าต่ำสุด")
    else:
        best = float(ok["contamination"].max())
        if best == grid[-1]:
            print(f"⚠️ งบ {budget:.2%} ยังไม่ถูกใช้เต็ม (ค่าที่เลือกอยู่ปลายบนของกริด) — ควรพิจารณาขยาย IF_CONTAMINATION_GRID")

    if save:
        table.to_csv(os.path.join(MODEL_DIR, "if_contamination_search.csv"), index=False)
        with open(os.path.join(MODEL_DIR, CONTAMINATION_FILE), "w", encoding="utf-8") as f:
            json.dump({"contamination": best,
                       "criterion": "largest contamination with Hybrid FPR <= budget on validation set",
                       "fpr_budget": budget, "grid": grid}, f, ensure_ascii=False, indent=2)
    return best, table


def load_chosen_contamination(default=0.01):
    """อ่านค่า contamination ที่ main_train.py เลือกไว้ (ให้ LOAO ประเมินระบบชุดเดียวกับที่ใช้งานจริง)"""
    path = os.path.join(MODEL_DIR, CONTAMINATION_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return float(json.load(f)["contamination"])
    print(f"⚠️ ไม่พบ {path} — ใช้ contamination เริ่มต้น {default}")
    return default
