import joblib, os
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from config import RF_PARAMS, MODEL_DIR
from src.rf_decision import rf_decide, BENIGN_LABEL

def train_rf(X_train, y_train, X_val, y_val):
    """y_train / y_val = ป้ายชนิดทราฟฟิก (Label) แบบ multi-class เพื่อให้ RF ระบุชนิดโจมตีได้"""
    model = RandomForestClassifier(**RF_PARAMS)
    model.fit(X_train, y_train)
    pred = model.predict(X_val)
    print("[Random Forest] Validation Report (multi-class):")
    print(classification_report(y_val, pred, zero_division=0))
    # สรุปแบบ Attack / Normal ด้วยกฎตัดสินเดียวกับที่ระบบ Hybrid ใช้งานจริง
    bin_pred, _, _ = rf_decide(model, X_val)
    bin_true = (y_val != BENIGN_LABEL).astype(int)
    print("[Random Forest] Validation Report (Normal vs Attack):")
    print(classification_report(bin_true, bin_pred, target_names=["Normal", "Attack"], zero_division=0))
    joblib.dump(model, os.path.join(MODEL_DIR, "rf_model.pkl"))
    print(f"✅ บันทึกโมเดลที่ {os.path.join(MODEL_DIR, 'rf_model.pkl')}")
    return model