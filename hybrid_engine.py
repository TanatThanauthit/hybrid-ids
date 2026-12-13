import joblib
import os
import pandas as pd
from src.risk_assessment import assess_risk
from src.rf_decision import rf_decide
from config import MODEL_DIR

class HybridDetector:
    """
    Hybrid Detector (ไฟล์หลักไฟล์เดียว)
    - mode="rf_first": Cascade RF -> IF ตามที่กำหนดในรายงาน (ค่าเริ่มต้น ระบบจริงใช้โหมดนี้)
                       เรียก IF เฉพาะเมื่อ RF ตัดสินว่า Normal (flow ที่ RF จับได้ไม่ต้องผ่าน IF)
    - mode="if_first": โหมดทดลอง ผลสุดท้าย Attack/Normal เหมือน rf_first ทุกกรณี (ต่างแค่ป้ายชื่อ)
                       ห้ามนำมารายงานเป็นสถาปัตยกรรมที่ให้ผลต่างจาก rf_first
    """
    def __init__(self, model_dir=None):
        model_dir = model_dir or MODEL_DIR
        self.rf = joblib.load(os.path.join(model_dir, "rf_model.pkl"))
        self.iforest = joblib.load(os.path.join(model_dir, "if_model.pkl"))
        # ทำนายทีละ flow: ใช้ 1 เธรดเพื่อเลี่ยง overhead ของการแตกงานข้ามเธรด (ไม่กระทบผลลัพธ์)
        self.rf.n_jobs = 1
        self.iforest.n_jobs = 1
        self.features = list(self.rf.feature_names_in_)

    def _if_result(self, X):
        """เรียก IF ครั้งเดียว: คืน (ผล IF: -1 = Anomaly / 1 = ปกติ, คะแนนผิดปกติ: ยิ่งสูงยิ่งผิดปกติ)
        เกณฑ์เดียวกับ IsolationForest.predict (score_samples < offset_)"""
        raw = float(self.iforest.score_samples(X)[0])
        return (-1 if raw < self.iforest.offset_ else 1), -raw

    def predict_flow(self, flow_dict, mode="rf_first"):
        missing = [f for f in self.features if f not in flow_dict]
        if missing:
            raise ValueError(f"flow ขาดฟีเจอร์ที่โมเดลต้องการ: {missing[:5]}")
        # สร้าง DataFrame
        X = pd.DataFrame([[flow_dict[f] for f in self.features]], columns=self.features)

        # RF แบบ multi-class: ได้ทั้งผล Attack/Normal และชนิดโจมตี (ดู src/rf_decision.py)
        is_attack, attack_types, attack_probas = rf_decide(self.rf, X)
        rf_label = int(is_attack[0])
        rf_type = str(attack_types[0])
        rf_proba = float(attack_probas[0])

        res = {}

        if mode == "rf_first":
            # โหมดดั้งเดิม: RF ก่อน -> IF
            if rf_label == 1:
                res = {"attack_type": rf_type, "detection_type": "Known Attack", "confidence": rf_proba, "is_known": True}
            else:
                if_pred, if_score = self._if_result(X)
                if if_pred == -1:
                    res = {"attack_type": "Unknown Anomaly", "detection_type": "Isolation Forest", "confidence": if_score, "is_known": False}
                else:
                    res = {"attack_type": "BENIGN", "detection_type": "Normal Traffic", "confidence": 1.0 - rf_proba, "is_known": True}

        elif mode == "if_first":
            # โหมดใหม่: IF ก่อน -> RF
            if_pred, if_score = self._if_result(X)
            if if_pred == -1:
                # ถ้า IF บอกว่า Anomaly ให้ RF มาช่วยเช็คว่าเป็น Known หรือ Unknown
                if rf_label == 1:
                    res = {"attack_type": rf_type, "detection_type": "Known Attack", "confidence": rf_proba, "is_known": True}
                else:
                    res = {"attack_type": "Unknown Anomaly", "detection_type": "Isolation Forest", "confidence": if_score, "is_known": False}
            else:
                # ถ้า IF บอกว่าปกติ ให้ RF ฟันธงอีกที (เผื่อ IF พลาด)
                if rf_label == 1:
                    res = {"attack_type": f"{rf_type} (Missed by IF)", "detection_type": "Known Attack", "confidence": rf_proba, "is_known": True}
                else:
                    res = {"attack_type": "BENIGN", "detection_type": "Normal Traffic", "confidence": 1.0 - rf_proba, "is_known": True}

        else:
            raise ValueError(f"mode ไม่ถูกต้อง: {mode!r} (ใช้ 'rf_first' หรือ 'if_first')")

        # ประเมินความเสี่ยง
        risk = assess_risk(
            prediction="Attack" if res["detection_type"] != "Normal Traffic" else "Normal",
            attack_type=res["attack_type"],
            confidence=res["confidence"],
            is_known=res["is_known"]
        )
        res.update(risk)
        res["risk_score"] = int(res["risk_score"] * 100) if res["risk_score"] <= 1.0 else res["risk_score"]
        return res