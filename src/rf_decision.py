import numpy as np

BENIGN_LABEL = "BENIGN"
ATTACK_THRESHOLD = 0.5


def rf_decide(rf, X):
    """
    แปลงผล Random Forest แบบ multi-class ให้เป็นผลที่ระบบ Hybrid ใช้งาน
    (ใช้ร่วมกันทุกไฟล์ เพื่อให้ตรรกะตัดสินใจตรงกันทั้งระบบ)

    Returns: (is_attack, attack_type, attack_proba)
    - attack_proba = 1 - P(BENIGN)
    - is_attack    = 1 เมื่อ attack_proba > 0.5  (ความหมายเดียวกับ RF แบบ binary เดิม
                     และไม่พลาด Attack ที่ความน่าจะเป็นกระจายไปหลายคลาสโจมตี)
    - attack_type  = คลาสโจมตีที่ความน่าจะเป็นสูงสุด (ไม่นับ BENIGN)
    """
    classes = np.asarray(rf.classes_)
    benign_idx = np.where(classes == BENIGN_LABEL)[0]
    if len(benign_idx) != 1 or len(classes) < 2:
        raise ValueError(
            "โมเดล RF ไม่ใช่แบบ multi-class ที่มีคลาส 'BENIGN' (อาจเป็นโมเดล binary เดิม) "
            "— กรุณาเทรนใหม่ด้วย main_train.py"
        )
    b = benign_idx[0]
    proba = rf.predict_proba(X)
    attack_proba = 1.0 - proba[:, b]
    attack_cols = np.delete(np.arange(len(classes)), b)
    best = attack_cols[np.argmax(proba[:, attack_cols], axis=1)]
    return (attack_proba > ATTACK_THRESHOLD).astype(int), classes[best], attack_proba
