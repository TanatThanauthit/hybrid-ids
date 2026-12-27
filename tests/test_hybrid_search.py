import numpy as np
import pandas as pd
import pytest

from src import hybrid_search as hs


def make_scores(seed=0, n=20000):
    """คะแนน RF มีค่าซ้ำมากแบบของจริง (ทีละ 0.01) ส่วน IF เป็นค่าต่อเนื่อง"""
    r = np.random.default_rng(seed)
    out = {}
    for part, size, shift in (("val", n, 0), ("test", 2 * n, 0), ("held", 500, 1)):
        out[f"rf_{part}"] = np.round(np.minimum(r.exponential(0.004 + 0.02 * shift, size), 1), 2)
        out[f"if_{part}"] = np.round(r.normal(0.45 + 0.05 * shift, 0.05, size), 9)
        out[f"stack_{part}"] = np.round(np.minimum(r.exponential(0.004 + 0.02 * shift, size), 1), 2)
    return out


@pytest.mark.parametrize("budget", [0.002, 0.005, 0.01, 0.02])
def test_no_method_exceeds_validation_budget(budget):
    res = hs.evaluate(make_scores(), budget)
    for method, r in res.items():
        if method == "RF_default" or method == "H0_current":
            continue            # เกณฑ์ 0.5 คงที่ ไม่ปรับตามงบ
        assert r["val"] <= budget + 1e-12, method
    # ทุกวิธีนอกจาก RF_cut ต้องใช้งบเต็ม จึงเทียบกันได้ยุติธรรม
    for method in [hs.BASELINE, *hs.HYBRIDS]:
        assert res[method]["val"] == pytest.approx(budget, abs=1e-4), method


def test_full_budget_uses_ties_as_expected_value():
    score = {"val": np.array([0.0] * 90 + [0.1] * 10), "held": np.array([0.1, 0.1, 0.0, 0.2])}
    r = hs.full_budget(score, 5)          # แจ้งได้ 5 แถว แต่คะแนน 0.1 มี 10 แถว จึงแจ้งครึ่งหนึ่ง
    assert r["val"] == pytest.approx(0.05)
    assert r["held"] == pytest.approx((1 + 0.5 * 2) / 4)


def test_random_if_gives_no_advantage_over_rf_full():
    """ถ้า IF เป็นคะแนนสุ่มล้วน วิธีที่ใช้งบเหลือกับ IF ต้องไม่ชนะ RF ที่ใช้งบเต็ม (กันการชนะเพราะใช้งบมากกว่า)"""
    diffs = []
    for seed in range(20):
        s = make_scores(seed)
        r = np.random.default_rng(100 + seed)
        for part in hs.PARTS:
            s[f"if_{part}"] = np.round(r.random(len(s[f"rf_{part}"])), 9)
        res = hs.evaluate(s, 0.01)
        diffs.append(res["H1_residual"]["held"] - res["RF_full"]["held"])
    assert np.mean(diffs) < 0.01


def raw_table():
    rows = []
    for seed in (1, 2):
        for c in ("A", "B", "C", "Heartbleed"):
            for m in [*hs.RF_ONLY, *hs.HYBRIDS]:
                dr = 0.5 + (0.1 if m == "H1_residual" else 0)
                if m == "H5_stacked":
                    dr = 1.0 if c == "A" else 0.4       # ดีเฉพาะ A
                rows.append({"seed": seed, "k": 40, "budget": 0.01, "held_out_attack": c, "n_samples": 10,
                             "method": m, "DR": dr, "Val_FPR": 0.01, "Test_FPR": 0.01})
    return pd.DataFrame(rows)


def test_auto_does_not_look_at_the_tested_attack():
    raw, picks = hs.add_auto(raw_table())
    picked = picks[picks["for"] == hs.AUTO].set_index("held_out_attack")["method"]
    assert picked["A"] == "H1_residual"       # H5 ชนะที่ A แต่ห้ามใช้ผลของ A มาเลือกให้ A
    a = raw[(raw["method"] == hs.AUTO) & (raw["held_out_attack"] == "A")]
    assert len(a) == 2 and np.allclose(a["DR"], 0.6)


def test_verdict_tie_is_not_a_win_and_rare_only_gain_is_partial():
    base = raw_table()
    summary = lambda t: hs.decide(hs.summarize(hs.add_auto(t)[0])[0], hs.add_auto(t)[1])["verdict"]
    tie = base.assign(DR=0.5)
    assert summary(tie) == "ไม่ชนะ"
    assert summary(base[base["method"] != "H5_stacked"].pipe(
        lambda d: pd.concat([d, base[base["method"] == "H5_stacked"].assign(DR=0.1)]))) == "ชนะ"
    rare = tie.copy()
    rare.loc[(rare["held_out_attack"] == "Heartbleed") & rare["method"].isin(hs.HYBRIDS), "DR"] = 1.0
    assert summary(rare).startswith("ช่วยบางชนิด")


def test_score_file_round_trip_and_param_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(hs, "SCORES", str(tmp_path))
    path = hs.score_path(1, 40, "Web Attack - XSS")
    s = make_scores(n=100)
    hs.save_scores(path, s, "Web Attack - XSS")
    name, back = hs.load_scores(path)
    assert name == "Web Attack - XSS" and np.array_equal(back["rf_held"], s["rf_held"])
    monkeypatch.setattr(hs, "SMOTE_TARGET_PER_CLASS", 1)
    with pytest.raises(SystemExit):
        hs.load_scores(path)


def test_close_scores_prefer_lower_fpr_and_rare_class_cannot_win():
    opts = pd.MultiIndex.from_tuples([("m1", 0.01), ("m2", 0.005), ("m3", 0.002)])
    dr = pd.DataFrame([[0.70, 0.695, 0.5]] * 4, index=list("ABCD"), columns=opts)
    fpr = pd.Series([0.0100, 0.0050, 0.0020], index=opts)
    assert hs.pick_option(dr, fpr) == ("m2", 0.005)         # ใกล้เคียงกัน เลือกที่เตือนผิดน้อยกว่า
    dr.loc["Heartbleed"] = [0.0, 0.0, 1.0]                  # m3 ดีเพราะคลาสเดียวที่มีตัวอย่างน้อย
    assert hs.pick_option(dr, fpr) != ("m3", 0.002)
