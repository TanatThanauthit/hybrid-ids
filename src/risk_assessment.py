from config import RISK_LOW, RISK_MEDIUM, RISK_HIGH

# รายชื่อการโจมตีที่รุนแรง (จะถูกใช้ก็ต่อเมื่อ attack_type เป็นชื่อคลาสจริง)
HIGH_SEVERITY_ATTACKS = [
    "DDoS", "DoS Hulk", "DoS GoldenEye", "DoS slowloris", "DoS Slowhttptest",
    "Heartbleed", "Infiltration", "Bot", "Botnet",
]

def assess_risk(prediction: str, attack_type: str, confidence: float, is_known: bool = True) -> dict:
    """
    ประเมินความเสี่ยงตามข้อกำหนดในรายงาน: Risk Score = 10 / 60 / 90
    
    Parameters:
    - prediction: "Attack" หรือ "Normal"
    - attack_type: ชื่อคลาส (เช่น "DDoS", "Unknown Anomaly")
    - confidence: ค่าความมั่นใจ (0.0-1.0)
    - is_known: True = Known Attack, False = Unknown Attack (Anomaly)
    """
    if prediction == "Normal":
        return {"risk_level": "Low", "risk_score": RISK_LOW, "action_recommend": "ไม่ต้องดำเนินการ"}

    # ตรวจสอบว่าเป็น High Severity หรือไม่
    is_high_severity = attack_type and any(h in (attack_type or "") for h in HIGH_SEVERITY_ATTACKS)

    # คำนวณ Risk Score ตามเกณฑ์ 10/60/90
    if is_high_severity:
        level, score, action = "High", RISK_HIGH, "แนะนำ Block Source IP หรือ Rate Limit ทันที"
    elif not is_known:
        # Unknown Attack (Anomaly) → Medium หรือ High ขึ้นกับ confidence
        if confidence >= 0.75:
            level, score, action = "High", RISK_HIGH, "แนะนำ Block Source IP หรือ Rate Limit ทันที"
        else:
            level, score, action = "Medium", RISK_MEDIUM, "ตรวจสอบ traffic จาก source IP"
    else:
        # Known Attack ที่ไม่รุนแรง → Medium
        level, score, action = "Medium", RISK_MEDIUM, "ตรวจสอบ traffic จาก source IP"

    return {"risk_level": level, "risk_score": score, "action_recommend": action}