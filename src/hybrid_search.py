"""
src/hybrid_search.py -- การทดลองเสริม: หาวิธีรวม RF กับ IF ที่ดีที่สุด เทียบกับ RF เดี่ยวที่งบ FPR เท่ากัน

ใช้ Leave-One-Attack-Out (LOAO) การแบ่งข้อมูล และ seed ชุดเดียวกับ src/matched_fpr_loao.py
รายการวิธีและกติกาตัดสินด้านล่างกำหนดไว้ก่อนรัน ห้ามเพิ่ม ลด หรือปรับหลังเห็นผล และต้องรายงานทุกวิธีรวมถึงวิธีที่แพ้

คู่เทียบ (ไม่ใช่ Hybrid)
  RF_default : RF ที่เกณฑ์ 0.5
  RF_cut     : RF ที่ลดเกณฑ์จน FPR บน Normal Validation ไม่เกินงบ (คือ RF_matched ในผลเดิม)
  RF_full    : คู่เทียบหลัก เหมือน RF_cut แต่ใช้งบจนเต็ม คะแนน RF มีค่าซ้ำกันมากจึงมักใช้งบไม่หมด
               ส่วนที่เหลือให้สุ่มแจ้งเตือนจาก flow ที่คะแนนเท่ากับเกณฑ์พอดี (คำนวณเป็นค่าคาดหมาย ไม่ได้สุ่มจริง)
               ถ้าไม่ทำแบบนี้ Hybrid จะได้เปรียบเพียงเพราะใช้งบมากกว่า
วิธี Hybrid
  H0_current  : ระบบปัจจุบัน RF > 0.5 แล้วให้งบที่เหลือทั้งหมดกับ IF
  H1_residual : ลดเกณฑ์ RF ให้ใช้งบก่อน แล้ว IF ใช้เฉพาะงบที่เหลือ
  H2_split25  : แบ่งงบให้ RF ร้อยละ 75 และ IF ร้อยละ 25
  H3_split50  : แบ่งงบให้ RF และ IF คนละครึ่ง
  H4_fisher   : รวมความผิดปกติของสองคะแนนเป็นคะแนนเดียว (Fisher) น้ำหนักเท่ากัน และยังแจ้งเตือนทุก flow ที่ RF > 0.5
  H5_stacked  : ใส่คะแนน IF เป็นคุณลักษณะเพิ่มอีก 1 ตัวให้ RF แล้วลดเกณฑ์จนเต็มงบแบบเดียวกับ RF_full

กติกาเลือก "วิธีที่สมดุลที่สุด" (ใช้เหมือนกันทั้ง Hybrid และ RF เดี่ยว) งบ 1% เป็นเพดาน ไม่ใช่เป้าหมาย
  1. ตัวเลือกคือทุกวิธีที่งบ FPR 0.2%, 0.5%, 0.75% และ 1%
  2. คะแนนสมดุล = ค่าที่ต่ำกว่าระหว่าง Detection Rate เฉลี่ยทุกคลาส กับค่าเฉลี่ยที่ตัดคลาสตัวอย่างน้อยมากออก
     การโจมตีชนิดเดียวที่มีตัวอย่างน้อยจึงทำให้วิธีใดชนะไม่ได้
  3. ตัวเลือกที่คะแนนสมดุลต่ำกว่าค่าสูงสุดไม่เกิน 0.01 ถือว่าใกล้เคียงกัน ให้เลือกตัวที่ FPR จริงบน Validation ต่ำที่สุด
  H_auto  : เลือกจากวิธี Hybrid ทั้ง 6 วิธี          RF_auto : เลือกจาก RF_default (เกณฑ์ 0.5), RF_cut และ RF_full
  การเลือกให้การโจมตีแต่ละชนิดดูเฉพาะผลของอีก 13 ชนิด ไม่ใช้ผลของชนิดที่กำลังทดสอบ

เกณฑ์ตัดทุกตัวมาจาก Normal Validation เท่านั้น ไม่ใช้การโจมตีที่กันออกหรือ Normal Test
กติกาตัดสินผลหลัก (k = 40): เทียบ H_auto กับ RF_full ที่งบเดียวกับที่ H_auto เลือก
  ชนะ         : ผลต่างเฉลี่ย >= 0.01 และเป็นบวกทุก seed ทั้งแบบรวมทุกคลาสและแบบตัดคลาสที่มีตัวอย่างน้อยมาก
                และ RF_auto ต้องไม่ดีกว่าทั้งสองด้าน (Detection สูงกว่าตั้งแต่ 0.01 โดย FPR ไม่สูงกว่า)
  ช่วยบางชนิด : ผ่านเฉพาะแบบรวมทุกคลาส
  ไม่ชนะ      : นอกเหนือจากนี้ (เสมอไม่นับว่าชนะ)
  ทุกกรณี FPR บน Normal Test ของ H_auto ต้องไม่สูงกว่า RF_full เกิน 0.0005
งบ 2% รายงานไว้เทียบกับผลเดิมเท่านั้น ไม่ใช้เลือกวิธี

วิธีรัน (จากโฟลเดอร์หลัก):
  python -m src.hybrid_search --seeds 42      # ลองรอบแรก
  python -m src.hybrid_search                 # seed 42,1,2 (ข้ามรอบที่เสร็จแล้ว)
  python -m src.hybrid_search --summary       # สรุปจากคะแนนที่เก็บไว้ ไม่ฝึกโมเดล

หยุดกลางคันด้วย Ctrl+C แล้วรันคำสั่งเดิมเพื่อทำต่อได้ (เสียเฉพาะรอบที่กำลังทำ)
เขียนเฉพาะ models/hybrid_search*.csv, .json และ _archive/hybrid_search* ไม่แตะโมเดลหรือผลเดิม

ข้อจำกัดที่ต้องรายงาน: ออกแบบวิธีหลังเห็นผล matched_fpr_loao_v2 ที่ใช้ seed ชุดเดียวกัน จึงเป็นการทดลองเชิงสำรวจ
และในรอบของการโจมตีอื่นที่ H_auto ใช้เลือกวิธี ชนิดที่กำลังทดสอบอยู่ในข้อมูลฝึก (แต่ไม่ได้ใช้ผลการตรวจพบของชนิดนั้น)
"""
import argparse
import json
import os
import time
import zipfile

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.model_selection import train_test_split

from config import BASE_DIR, DATA_DIR, IF_PARAMS, MODEL_DIR, RF_PARAMS, SMOTE_TARGET_PER_CLASS
from src.matched_fpr_loao import RARE, RAW as OLD_RAW, SCORE_DECIMALS, cut_for
from src.preprocessing import clean_data, load_cicids, split_features_labels
from src.resampling import apply_smote
from src.rf_decision import ATTACK_THRESHOLD, BENIGN_LABEL, rf_decide

RAW = os.path.join(MODEL_DIR, "hybrid_search.csv")
SUMMARY = os.path.join(MODEL_DIR, "hybrid_search_summary.csv")
PER_CLASS = os.path.join(MODEL_DIR, "hybrid_search_per_class.csv")
VERDICT = os.path.join(MODEL_DIR, "hybrid_search_verdict.json")
SCORES = os.path.join(BASE_DIR, "_archive", "hybrid_search_scores")   # คะแนนรายรอบ (อยู่ใน .gitignore)
RESULT_ZIP = os.path.join(BASE_DIR, "_archive", "hybrid_search_results.zip")

BASELINE = "RF_full"
HYBRIDS = ["H0_current", "H1_residual", "H2_split25", "H3_split50", "H4_fisher", "H5_stacked"]
RF_ONLY = ["RF_default", "RF_cut", BASELINE]
AUTO, RF_AUTO = "H_auto", "RF_auto"
BUDGETS = [0.002, 0.005, 0.0075, 0.01, 0.02]
CEILING = 0.01                      # งบ FPR สูงสุดที่ใช้เลือกวิธี
AUTO_BUDGET = 0.0                   # ค่าในคอลัมน์ budget ของแถว H_auto/RF_auto (งบจริงอยู่ใน picked_budget)
CLOSE = 0.01                        # คะแนนสมดุลต่างกันไม่เกินนี้ถือว่าใกล้เคียงกัน
MIN_GAIN = 0.01
MAX_EXTRA_FPR = 0.0005
PARTS = ("val", "test", "held")


# ---------------------------------------------------------------- ฝึกและเก็บคะแนน
def train_round(X, y, held_out, seed, k):
    """ฝึกหนึ่งรอบ คืนคะแนนของ Normal Validation, Normal Test และการโจมตีที่กันออก (แบ่งข้อมูลเหมือน matched_fpr_loao)"""
    normal = np.where(y == BENIGN_LABEL)[0]
    held = np.where(y == held_out)[0]
    known = np.where((y != BENIGN_LABEL) & (y != held_out))[0]
    n_rest, n_test = train_test_split(normal, test_size=0.2, random_state=seed)
    n_train, n_val = train_test_split(n_rest, test_size=0.125, random_state=seed)
    train = np.concatenate([known, n_train])

    ranker = RandomForestClassifier(n_estimators=50, random_state=seed, n_jobs=-1)
    ranker.fit(X.iloc[train], (y[train] != BENIGN_LABEL).astype(int))
    cols = list(X.columns[np.argsort(-ranker.feature_importances_, kind="stable")][:k])
    del ranker

    X_bal, y_bal = apply_smote(X[cols].iloc[train], pd.Series(y[train]), random_state=seed)
    params = {**RF_PARAMS, "random_state": seed}
    parts = dict(zip(PARTS, (X[cols].iloc[i] for i in (n_val, n_test, held))))

    def if_score(d):
        return np.round(-iforest.score_samples(d), SCORE_DECIMALS)

    def rf_score(model, d):
        return np.round(rf_decide(model, d)[2], SCORE_DECIMALS)

    out = {}
    iforest = IsolationForest(**{**IF_PARAMS, "random_state": seed}).fit(X[cols].iloc[n_train])
    for name, d in parts.items():
        out[f"if_{name}"] = if_score(d)
    rf = RandomForestClassifier(**params).fit(X_bal, y_bal)
    for name, d in parts.items():
        out[f"rf_{name}"] = rf_score(rf, d)
    del rf
    stacked = RandomForestClassifier(**params).fit(X_bal.assign(IF_score=if_score(X_bal)), y_bal)
    for name, d in parts.items():
        out[f"stack_{name}"] = rf_score(stacked, d.assign(IF_score=out[f"if_{name}"]))
    return out


def score_path(seed, k, held_out):
    safe = "".join(c if c.isalnum() else "_" for c in held_out)
    return os.path.join(SCORES, f"s{seed}_k{k}_{safe}.npz")


def params_tag():
    return json.dumps({"rf": RF_PARAMS, "if": IF_PARAMS, "smote": SMOTE_TARGET_PER_CLASS}, sort_keys=True, default=str)


def save_scores(path, scores, held_out):
    os.makedirs(SCORES, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        np.savez_compressed(f, held_out=held_out, params=params_tag(), **scores)
    os.replace(tmp, path)            # เขียนให้เสร็จก่อนแล้วจึงแทนที่ กันไฟล์เสียถ้าหยุดกลางคัน


def load_scores(path):
    with np.load(path) as z:
        if str(z["params"]) != params_tag():
            raise SystemExit(f"❌ {path} มาจากพารามิเตอร์ชุดอื่น ให้ย้ายโฟลเดอร์ {SCORES} ออกก่อนรันใหม่")
        return str(z["held_out"]), {n: z[n] for n in z.files if n not in ("held_out", "params")}


# ---------------------------------------------------------------- วิธีรวมคะแนน
def full_budget(score, allowed):
    """อัตราแจ้งเตือนของเกณฑ์เดียวที่ใช้งบจนเต็ม โดยสุ่มแจ้งบางส่วนของ flow ที่คะแนนเท่ากับเกณฑ์ (ค่าคาดหมาย)"""
    cut = cut_for(score["val"], allowed)
    tied = int((score["val"] == cut).sum())
    frac = (allowed - int((score["val"] > cut).sum())) / tied if tied else 0.0
    return {n: float((s > cut).mean() + frac * (s == cut).mean()) for n, s in score.items()}


def rf_then_if(rf, iso, rf_allowed, allowed, rf_cut=None):
    """RF ใช้งบ rf_allowed แถว (หรือใช้เกณฑ์ rf_cut ที่กำหนด) แล้ว IF ใช้งบที่เหลือจนครบ allowed แถว"""
    if rf_cut is None:
        rf_cut = cut_for(rf["val"], rf_allowed)
    passed = rf["val"] <= rf_cut
    if_cut = cut_for(iso["val"][passed], allowed - int((~passed).sum()))
    return {n: float(((rf[n] > rf_cut) | (iso[n] > if_cut)).mean()) for n in PARTS}


def tail(reference, x):
    """สัดส่วน Normal Validation ที่คะแนนสูงเท่ากับหรือมากกว่า x (ยิ่งน้อยยิ่งผิดปกติ)"""
    ref = np.sort(reference)
    return (len(ref) - np.searchsorted(ref, x, side="left") + 1) / (len(ref) + 1)


def fisher(rf, iso):
    out = {}
    for n in PARTS:
        s = -np.log(tail(rf["val"], rf[n])) - np.log(tail(iso["val"], iso[n]))
        out[n] = np.where(rf[n] > ATTACK_THRESHOLD, np.inf, np.round(s, SCORE_DECIMALS))
    return out


def evaluate(scores, budget):
    rf, iso, stack = ({n: scores[f"{m}_{n}"] for n in PARTS} for m in ("rf", "if", "stack"))
    allowed = int(np.floor(budget * len(rf["val"])))
    cut = cut_for(rf["val"], allowed)
    fused = fisher(rf, iso)
    fused_cut = cut_for(fused["val"], allowed)
    return {
        "RF_default": {n: float((rf[n] > ATTACK_THRESHOLD).mean()) for n in PARTS},
        "RF_cut": {n: float((rf[n] > cut).mean()) for n in PARTS},
        "RF_full": full_budget(rf, allowed),
        "H0_current": rf_then_if(rf, iso, None, allowed, rf_cut=ATTACK_THRESHOLD),
        "H1_residual": rf_then_if(rf, iso, allowed, allowed),
        "H2_split25": rf_then_if(rf, iso, int(0.75 * allowed), allowed),
        "H3_split50": rf_then_if(rf, iso, int(0.50 * allowed), allowed),
        "H4_fisher": {n: float((fused[n] > fused_cut).mean()) for n in PARTS},
        "H5_stacked": full_budget(stack, allowed),
    }


def balanced_score(dr):
    """dr: Detection Rate รายคลาส (index = ชื่อคลาส, คอลัมน์ = ตัวเลือก)"""
    return np.minimum(dr.mean(), dr[~dr.index.isin(RARE)].mean())


def pick_option(dr, fpr):
    """ในตัวเลือกที่คะแนนสมดุลใกล้เคียงค่าสูงสุด เลือกตัวที่ FPR ต่ำสุด (ถ้าเท่ากันอีก เลือกคะแนนสูงกว่า)"""
    score = balanced_score(dr)
    close = score[score >= score.max() - CLOSE - 1e-12]
    order = pd.DataFrame({"fpr": fpr[close.index].round(5), "score": -close})
    return order.sort_values(["fpr", "score"], kind="stable").index[0]


def with_diff(raw):
    base = raw[raw["method"] == BASELINE].set_index(["seed", "budget", "held_out_attack"])[["DR", "Test_FPR"]]
    raw = raw.join(base.rename(columns={"DR": "base_DR", "Test_FPR": "base_FPR"}),
                   on=["seed", "budget", "held_out_attack"])
    raw["diff"] = raw["DR"] - raw["base_DR"]
    return raw


def add_auto(raw):
    """เพิ่มแถว H_auto และ RF_auto โดยเลือกตัวเลือกให้แต่ละคลาสจากผลของคลาสอื่นเท่านั้น"""
    raw = with_diff(raw)
    raw["picked"], raw["picked_budget"] = raw["method"], raw["budget"]
    rows, picks = [], []
    usable = raw[raw["budget"] <= CEILING]
    for auto, methods in ((AUTO, HYBRIDS), (RF_AUTO, RF_ONLY)):
        d = usable[usable["method"].isin(methods)]
        dr = d.pivot_table(index="held_out_attack", columns=["method", "budget"], values="DR")
        fpr = d.pivot_table(index="held_out_attack", columns=["method", "budget"], values="Val_FPR")
        for held_out in dr.index:
            f = fpr.drop(index=held_out).mean()
            f = f[f <= f.index.get_level_values("budget") + 1e-9]      # ตัดตัวเลือกที่เกินงบของตัวเอง
            method, budget = pick_option(dr.drop(index=held_out)[f.index], f)
            chosen = d[(d["held_out_attack"] == held_out) & (d["method"] == method) & (d["budget"] == budget)]
            rows.append(chosen.assign(method=auto, budget=AUTO_BUDGET))
            picks.append({"for": auto, "held_out_attack": held_out, "method": method, "budget": float(budget)})
    return pd.concat([raw, *rows], ignore_index=True), pd.DataFrame(picks)


# ---------------------------------------------------------------- สรุปผล
def summarize(raw):
    out = []
    for scope, d in (("all", raw), ("no_rare", raw[~raw["held_out_attack"].isin(RARE)])):
        per_seed = d.groupby(["budget", "method", "seed"])[["DR", "diff", "Val_FPR", "Test_FPR", "base_FPR"]].mean()
        g = per_seed.groupby(["budget", "method"])
        t = g.mean().rename(columns={"diff": "diff_vs_RF_full", "base_FPR": "RF_full_Test_FPR"})
        t["diff_min_seed"], t["diff_max_seed"] = g["diff"].min(), g["diff"].max()
        per_class = d.groupby(["budget", "method", "held_out_attack"])[["DR", "diff"]].mean()
        c = per_class.groupby(["budget", "method"])
        t["classes_DR_ge_50"] = c["DR"].agg(lambda v: int((v >= 0.5).sum()))
        t["classes_better"] = c["diff"].agg(lambda v: int((v > 0.01).sum()))
        t["classes_worse"] = c["diff"].agg(lambda v: int((v < -0.01).sum()))
        t["n_classes"], t["n_seeds"] = c.size(), g.size()
        t.insert(0, "scope", scope)
        out.append(t.reset_index())
    summary = pd.concat(out, ignore_index=True)
    per_class = raw.groupby(["budget", "held_out_attack", "method"]).agg(
        n_samples=("n_samples", "first"), DR=("DR", "mean"), diff_vs_RF_full=("diff", "mean"),
        Test_FPR=("Test_FPR", "mean"), picked=("picked", "first"), picked_budget=("picked_budget", "first")).reset_index()
    return summary, per_class


def decide(summary, picks):
    """ใช้กติกาที่กำหนดไว้ล่วงหน้าในหัวไฟล์"""
    s = summary[summary["budget"] == AUTO_BUDGET].set_index(["scope", "method"])
    checks = {}
    for scope in ("all", "no_rare"):
        h, r = s.loc[(scope, AUTO)], s.loc[(scope, RF_AUTO)]
        extra = float(h["Test_FPR"] - h["RF_full_Test_FPR"])
        dominated = bool(r["DR"] >= h["DR"] + MIN_GAIN and r["Test_FPR"] <= h["Test_FPR"])
        checks[scope] = {
            "H_auto_DR": float(h["DR"]), "H_auto_FPR": float(h["Test_FPR"]),
            "RF_full_same_budget_DR": float(h["DR"] - h["diff_vs_RF_full"]), "diff": float(h["diff_vs_RF_full"]),
            "diff_min_seed": float(h["diff_min_seed"]), "extra_test_FPR": extra,
            "RF_auto_DR": float(r["DR"]), "RF_auto_FPR": float(r["Test_FPR"]), "dominated_by_RF_auto": dominated,
            "passed": bool(h["diff_vs_RF_full"] >= MIN_GAIN and h["diff_min_seed"] > 0
                           and extra <= MAX_EXTRA_FPR and not dominated)}
    if checks["all"]["passed"] and checks["no_rare"]["passed"]:
        verdict = "ชนะ"
    elif checks["all"]["passed"]:
        verdict = "ช่วยบางชนิด (ผลต่างขึ้นกับคลาสที่มีตัวอย่างน้อยมาก)"
    else:
        verdict = "ไม่ชนะ"
    label = picks["method"] + " @ " + (picks["budget"] * 100).map("{:g}%".format)
    return {"verdict": verdict, "checks": checks,
            "picked": {a: label[picks["for"] == a].value_counts().to_dict() for a in (AUTO, RF_AUTO)}}


def compare_with_old(raw, k):
    """ตรวจว่ารอบนี้ฝึกได้ผลตรงกับ matched_fpr_loao_v2.csv (RF_cut = RF_matched, H0_current = Hybrid)"""
    if not os.path.exists(OLD_RAW):
        return None
    old = pd.read_csv(OLD_RAW)
    old = old[old["k"] == k]
    out = {}
    for method, col in (("RF_cut", "RF_matched_DR"), ("H0_current", "Hybrid_DR")):
        m = raw[raw["method"] == method].merge(old, on=["seed", "budget", "held_out_attack"])
        if len(m):
            out[method] = {"rows": len(m), "max_abs_diff": float((m["DR"] - m[col]).abs().max())}
    return out or None


def report(seeds, budgets, k):
    rows, complete = [], []
    n_classes = None
    for seed in seeds:
        prefix = f"s{seed}_k{k}_"
        files = sorted(f for f in os.listdir(SCORES) if f.startswith(prefix) and f.endswith(".npz")) \
            if os.path.isdir(SCORES) else []
        seed_rows = []
        for name in files:
            held_out, scores = load_scores(os.path.join(SCORES, name))
            for budget in budgets:
                for method, r in evaluate(scores, budget).items():
                    seed_rows.append({"seed": seed, "k": k, "budget": budget, "held_out_attack": held_out,
                                      "n_samples": len(scores["rf_held"]), "method": method,
                                      "DR": r["held"], "Val_FPR": r["val"], "Test_FPR": r["test"]})
        n_classes = max(n_classes or 0, len(files))
        rows.append((seed, len(files), seed_rows))
    for seed, n, seed_rows in rows:
        if n and n == n_classes:
            complete.append(pd.DataFrame(seed_rows))
        else:
            print(f"⚠️ seed {seed} เสร็จ {n} รอบ ยังไม่ครบ จึงไม่นำมาสรุป")
    if not complete or n_classes < 3:
        print("ยังไม่มี seed ที่เสร็จครบทุกคลาส")
        return None

    raw, picks = add_auto(pd.concat(complete, ignore_index=True))
    summary, per_class = summarize(raw)
    raw.to_csv(RAW, index=False)
    summary.to_csv(SUMMARY, index=False)
    per_class.to_csv(PER_CLASS, index=False)
    result = {"k": k, "seeds": sorted(int(s) for s in raw["seed"].unique()), "n_classes": n_classes,
              "check_against_v2": compare_with_old(raw, k), "picks": picks.to_dict("records")}
    result.update(decide(summary, picks))
    with open(VERDICT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with zipfile.ZipFile(RESULT_ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for path in (RAW, SUMMARY, PER_CLASS, VERDICT):
            z.write(path, os.path.basename(path))

    fixed = summary[summary["budget"] != AUTO_BUDGET]
    for scope, title in (("all", "ทุกคลาส"), ("no_rare", "ตัด Heartbleed และ Infiltration")):
        for col, what in (("DR", "Detection Rate เฉลี่ย"), ("Test_FPR", "FPR จริงบน Normal Test")):
            table = fixed[fixed["scope"] == scope].pivot(index="method", columns="budget", values=col)
            print(f"\n=== {what} ({title}) แยกตามงบ FPR ===")
            print(table.to_string(float_format=lambda v: f"{v:.4f}"))
    for budget, title in ((CEILING, f"งบ {CEILING:.0%}"), (AUTO_BUDGET, "วิธีที่สมดุลที่สุด")):
        table = per_class[per_class["budget"] == budget].pivot(index="held_out_attack", columns="method", values="DR")
        print(f"\n=== Detection Rate รายคลาส {title} ===")
        print(table.to_string(float_format=lambda v: f"{v:.4f}"))
    if result["check_against_v2"]:
        print("\nเทียบกับผลเดิม matched_fpr_loao_v2:", result["check_against_v2"])
    print("\nวิธีที่ถูกเลือก (จำนวนคลาส):")
    for auto, chosen in result["picked"].items():
        print(f"  {auto}: {chosen}")
    for scope, c in result["checks"].items():
        print(f"  {scope:<8} H_auto {c['H_auto_DR']:.4f} (FPR {c['H_auto_FPR']:.4f}) | RF งบเดียวกัน "
              f"{c['RF_full_same_budget_DR']:.4f} | ต่าง {c['diff']:+.4f} (seed ต่ำสุด {c['diff_min_seed']:+.4f}) | "
              f"RF_auto {c['RF_auto_DR']:.4f} (FPR {c['RF_auto_FPR']:.4f})")
    note = "" if len(result["seeds"]) >= 3 else "  (ผลชั่วคราว ยังไม่ครบ 3 seed)"
    print(f"\nผลตามกติกาที่กำหนดไว้: {result['verdict']}{note}")
    print(f"✅ ไฟล์ผลสำหรับส่ง: {RESULT_ZIP}")
    return result


def main():
    ap = argparse.ArgumentParser(description="หาวิธีรวม RF กับ IF ที่ดีที่สุด เทียบ RF เดี่ยวที่งบ FPR เท่ากัน")
    ap.add_argument("--k", type=int, default=40)
    ap.add_argument("--seeds", default="42,1,2")
    ap.add_argument("--summary", action="store_true", help="สรุปจากคะแนนที่เก็บไว้เท่านั้น")
    args = ap.parse_args()
    seeds = [int(v) for v in args.seeds.split(",")]
    if args.summary:
        report(seeds, BUDGETS, args.k)
        return

    files = sorted(os.path.join(DATA_DIR, f) for f in os.listdir(DATA_DIR) if f.endswith(".csv")) \
        if os.path.isdir(DATA_DIR) else []
    if not files:
        raise SystemExit("❌ ไม่พบ CSV ใน data/")
    X, _, y_multi = split_features_labels(clean_data(load_cicids(files)))
    y = y_multi.to_numpy()
    attacks = [a for a in pd.unique(y) if a != BENIGN_LABEL]
    todo = [(s, a) for s in seeds for a in attacks if not os.path.exists(score_path(s, args.k, a))]
    print(f"ทั้งหมด {len(seeds) * len(attacks)} รอบ เหลือ {len(todo)} รอบ")
    times = []
    for i, (seed, held_out) in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] seed={seed} กันออก: {held_out}")
        t0 = time.perf_counter()
        save_scores(score_path(seed, args.k, held_out), train_round(X, y, held_out, seed, args.k), held_out)
        times.append(time.perf_counter() - t0)
        left = np.mean(times) * (len(todo) - i) / 60
        print(f"  เสร็จใน {times[-1] / 60:.1f} นาที | เหลืออีกประมาณ {left:.0f} นาที")
    report(seeds, BUDGETS, args.k)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("\nหยุดแล้ว รันคำสั่งเดิมเพื่อทำต่อจากรอบที่เสร็จล่าสุด")
