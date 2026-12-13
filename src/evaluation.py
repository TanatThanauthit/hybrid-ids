import numpy as np
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score, confusion_matrix
)
from src.rf_decision import rf_decide


def compute_metrics(y_true, y_pred):
    """เมตริกแบบ Normal(0) / Attack(1) ใช้ร่วมกันใน main_train.py และ ablation_study.py"""
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "Accuracy": accuracy_score(y_true, y_pred),
        "Precision": precision_score(y_true, y_pred, zero_division=0),
        "Recall": recall_score(y_true, y_pred, zero_division=0),
        "F1": f1_score(y_true, y_pred, zero_division=0),
        "FPR": fp / (fp + tn) if (fp + tn) else 0.0,
        "TP": int(tp), "FP": int(fp), "TN": int(tn), "FN": int(fn),
    }


def predict_systems(rf, iforest, X):
    """
    ทำนายแบบ batch ของ 3 ระบบ (ผลเป็น Normal=0 / Attack=1)
    Hybrid = Cascade RF -> IF: RF ว่า Attack = Attack, RF ว่า Normal แล้ว IF ว่า Anomaly = Attack
    Returns: rf_pred, rf_type, if_pred, hybrid_pred
    """
    rf_pred, rf_type, _ = rf_decide(rf, X)
    if_pred = (iforest.predict(X) == -1).astype(int)
    hybrid_pred = np.where(rf_pred == 1, 1, if_pred)
    return rf_pred, rf_type, if_pred, hybrid_pred
