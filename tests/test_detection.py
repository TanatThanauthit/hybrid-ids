import numpy as np
import pandas as pd
import pytest

from src.matched_fpr_loao import cut_for
from src.risk_assessment import assess_risk


@pytest.mark.parametrize("attack, known, conf, level, score", [
    ("DDoS", True, 0.9, "High", 90),
    ("Bot", True, 0.9, "High", 90),
    ("PortScan", True, 0.9, "Medium", 60),
    ("Web Attack - XSS", True, 0.9, "Medium", 60),
    ("Unknown Anomaly", False, 0.75, "High", 90),
    ("Unknown Anomaly", False, 0.74, "Medium", 60),
])
def test_risk_rules(attack, known, conf, level, score):
    r = assess_risk("Attack", attack, conf, known)
    assert (r["risk_level"], r["risk_score"]) == (level, score)


def test_normal_is_low():
    assert assess_risk("Normal", "BENIGN", 1.0)["risk_score"] == 10


def flow(nids, value):
    return {f: value for f in nids.detector.features}


def test_cascade(nids):
    assert nids.detector.predict_flow(flow(nids, 0.0))["detection_type"] == "Normal Traffic"
    known = nids.detector.predict_flow(flow(nids, 20.0))
    assert (known["attack_type"], known["risk_level"]) == ("DDoS", "High")
    unknown = nids.detector.predict_flow(flow(nids, 6.0))     # ไกลจาก Normal แต่ RF ยังจัดเป็น Normal
    assert (unknown["attack_type"], unknown["is_known"]) == ("Unknown Anomaly", False)


def test_missing_feature_is_rejected(nids):
    with pytest.raises(ValueError):
        nids.detector.predict_flow({"f1": 0.0})


def test_cut_never_exceeds_budget():
    rng = np.random.default_rng(0)
    for _ in range(300):
        s = rng.integers(0, 8, rng.integers(1, 40)) / 8        # มีค่าซ้ำจำนวนมาก
        allowed = int(rng.integers(-2, 45))
        assert (s > cut_for(s, allowed)).sum() <= max(allowed, 0)


def test_plot_uses_multiclass_results(monkeypatch, tmp_path):
    from src import plot_comparison as pc
    monkeypatch.setattr(pc, "MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(pc, "PLOT_DIR", str(tmp_path / "plots"))
    df = pd.DataFrame({"held_out_attack": ["A"], "RF_DetectionRate": [0.1], "IF_DetectionRate": [0.2],
                       "Hybrid_DetectionRate": [0.3]})
    df.to_csv(tmp_path / "leave_one_attack_out_results.csv", index=False)     # ผล RF สองคลาส ต้องไม่ถูกใช้
    with pytest.raises(SystemExit):
        pc.main()
    for name in (pc.MAIN_CSV, pc.K40_CSV):
        df.to_csv(tmp_path / name, index=False)
    pc.main()
    assert len(list((tmp_path / "plots").glob("*.png"))) == 2
