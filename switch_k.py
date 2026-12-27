"""
switch_k.py -- เปลี่ยนการทดลองหลักไปใช้ค่า k ที่เลือกจาก Validation set และย้อนกลับได้

รันจากโฟลเดอร์หลักของโปรเจกต์ (ปิด app.py ก่อน):
    python switch_k.py run        # สำรองของเดิม -> เลือก k -> ฝึกโมเดล -> รันการทดลองใหม่ (หยุดแล้วรันซ้ำเพื่อทำต่อได้)
    python switch_k.py bench      # วัดเวลาตอบสนองใหม่ (ฐานข้อมูลแยก ปิด LINE/อีเมล) แล้วรวมไฟล์ผลเป็น zip
    python switch_k.py restore    # คืนโมเดล ไฟล์ผล และ config.py ชุดก่อนเปลี่ยน

run --k N  ใช้ค่า k ที่ระบุเองแทนค่าที่เลือกได้
"""
import argparse
import json
import os
import re
import runpy
import secrets
import shutil
import socket
import subprocess
import sys
import time
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(BASE, "models")
CONFIG = os.path.join(BASE, "config.py")
ARCHIVE = os.path.join(BASE, "_archive")
STATE = os.path.join(ARCHIVE, "switch_k_state.json")
RESULT_ZIP = os.path.join(ARCHIVE, "k_results.zip")
LOG = os.path.join(MODELS, "switch_k_log.txt")
LOAO = "leave_one_attack_out_{}{}_mc.csv"
TOP_K_RE = re.compile(r"^(TOP_K_FEATURES\s*=\s*)(\d+)", re.M)
# ค่าว่างกันไม่ให้ app.py อ่านโทเคนจริงจาก .env ระหว่างวัดเวลา
BENCH_BLANK = ["LINE_CHANNEL_ACCESS_TOKEN", "LINE_USER_ID", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_FROM", "EMAIL_TO"]


def read_top_k(path=CONFIG):
    with open(path, encoding="utf-8", newline="") as f:
        return int(TOP_K_RE.search(f.read()).group(2))


def write_top_k(k, path=CONFIG):
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    text, n = TOP_K_RE.subn(rf"\g<1>{k}", text)
    if n != 1:
        raise SystemExit("❌ ไม่พบบรรทัด TOP_K_FEATURES ใน config.py")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_state():
    return load_json(STATE) if os.path.exists(STATE) else None


def save_state(state):
    os.makedirs(ARCHIVE, exist_ok=True)
    tmp = STATE + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE)


def python(*args):
    """รันสคริปต์ของโปรเจกต์ แสดงผลบนจอและเก็บลง log พร้อมกัน หยุดทันทีถ้าล้มเหลว"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "MPLBACKEND": "Agg"}
    print(f"\n>>> python {' '.join(args)}")
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"\n>>> python {' '.join(args)}  [{time.strftime('%Y-%m-%d %H:%M:%S')}]\n")
        p = subprocess.Popen([sys.executable, *args], cwd=BASE, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        for line in p.stdout:
            print(line, end="")
            log.write(line)
        if p.wait() != 0:
            raise SystemExit(f"❌ {' '.join(args)} ล้มเหลว — แก้สาเหตุแล้วรัน python switch_k.py run ซ้ำเพื่อทำต่อ "
                             "หรือ python switch_k.py restore เพื่อย้อนกลับ")


def snapshot(prefix):
    """สำเนา models/ (รวม .pkl) และ config.py ไว้ใน _archive/"""
    name = os.path.join(ARCHIVE, f"{prefix}_{time.strftime('%Y%m%d-%H%M%S')}")
    dst, n = name, 1
    while os.path.exists(dst):
        n += 1
        dst = f"{name}-{n}"
    shutil.copytree(MODELS, os.path.join(dst, "models"))
    shutil.copy2(CONFIG, os.path.join(dst, "config.py"))
    return dst


def apply_k(state):
    write_top_k(state["k"])
    print(f"ตั้ง TOP_K_FEATURES = {state['k']} ใน config.py")


def check_training(state):
    """โมเดลที่ฝึกต้องได้ผล Test เท่ากับแถวของ k เดียวกันใน k_comparison_test.csv"""
    import pandas as pd
    t = pd.read_csv(os.path.join(MODELS, "k_comparison_test.csv"))
    row = t[t["k"] == state["k"]]
    if row.empty:
        print(f"⚠️ k = {state['k']} ไม่อยู่ในการเปรียบเทียบ จึงตรวจความตรงกันไม่ได้")
        return
    m = load_json(os.path.join(MODELS, "test_metrics.json"))
    pairs = [(m[name][c], int(row.iloc[0][f"{p}_{c}"])) for name, p in
             (("Random Forest", "RF"), ("Hybrid (RF -> IF)", "Hybrid")) for c in ("FN", "FP")]
    same = all(a == b for a, b in pairs)
    print(("✅ ผลของโมเดลที่ฝึกตรงกับ k_comparison_test.csv" if same else
           "⚠️ ผลของโมเดลที่ฝึกไม่ตรงกับ k_comparison_test.csv") + f" (RF FN/FP, Hybrid FN/FP): {pairs}")


def build_loao(state):
    """ผล LOAO หลัก (_mc.csv) = ผลของ k ที่เลือก ณ contamination ที่จูนใหม่ และเก็บผลหลักเดิมเป็น _k<เดิม>_mc.csv
    IF ใช้ contamination กำหนดเกณฑ์ตัดสินเท่านั้น จึงอ่านผลจากไฟล์ sweep ได้โดยไม่ต้องฝึกใหม่"""
    import numpy as np
    import pandas as pd
    k, old_k = state["k"], state["old_k"]
    before = os.path.join(state["backup"], "models")
    if k != old_k:
        for kind in ("results", "sweep"):
            shutil.copy2(os.path.join(before, LOAO.format(kind, "")), os.path.join(MODELS, LOAO.format(kind, f"_k{old_k}")))
    src = "" if k == old_k else f"_k{k}"
    if not all(os.path.exists(os.path.join(MODELS, LOAO.format(kind, src))) for kind in ("results", "sweep")):
        print(f"ยังไม่มีผล LOAO ที่ k = {k} จึงต้องรันใหม่ (ใช้เวลานาน)")
        python("-m", "src.leave_one_attack_out", "--k", str(k), "--rf", "multiclass")
    results = pd.read_csv(os.path.join(MODELS, LOAO.format("results", src)))
    sweep = pd.read_csv(os.path.join(MODELS, LOAO.format("sweep", src)))
    c = load_json(os.path.join(MODELS, "if_contamination.json"))["contamination"]
    at_c = sweep[np.isclose(sweep["contamination"], c)].set_index("held_out_attack")
    if set(at_c.index) != set(results["held_out_attack"]):
        raise SystemExit(f"❌ ไฟล์ sweep ของ k = {k} ไม่มีผลครบทุกคลาสที่ contamination = {c}")
    rates = [col for col in results.columns if col.endswith(("DetectionRate", "FPR"))]
    results[rates] = at_c.loc[results["held_out_attack"], rates].to_numpy()
    results.to_csv(os.path.join(MODELS, LOAO.format("results", "")), index=False)
    sweep.to_csv(os.path.join(MODELS, LOAO.format("sweep", "")), index=False)
    print(f"✅ ผล LOAO หลัก: k = {k}, contamination = {c}")
    print(results[["RF_DetectionRate", "IF_DetectionRate", "Hybrid_DetectionRate", "RF_FPR", "Hybrid_FPR"]].mean().round(4).to_string())


def matched_fpr(state):
    import pandas as pd
    path = os.path.join(MODELS, "matched_fpr_loao_v2_summary.csv")
    if os.path.exists(path) and state["k"] in set(pd.read_csv(path)["k"]):
        print(f"มีผลเทียบที่ FPR เท่ากันของ k = {state['k']} แล้ว (ไม่ขึ้นกับ contamination) ไม่ต้องรันใหม่")
    else:
        python("-m", "src.matched_fpr_loao", "--ks", str(state["k"]))


STEPS = [
    ("เลือก k จาก Validation set", "select", lambda s: python("-m", "src.select_k")),
    ("ตั้งค่า k ใน config.py", "config", apply_k),
    ("ฝึกโมเดลหลัก", "train", lambda s: python("main_train.py")),
    ("ตรวจว่าโมเดลตรงกับผลเปรียบเทียบ", "check", check_training),
    ("Ablation RF / IF / Hybrid", "ablation", lambda s: python("-m", "src.ablation_study")),
    ("เปรียบเทียบ SMOTE", "smote", lambda s: python("-m", "src.compare_smote")),
    ("ROC / PR / Confusion Matrix", "metrics", lambda s: (python("-m", "src.evaluate_metrics"), python("extra_metrics.py"))),
    ("ตรวจแถวซ้ำและป้ายขัดแย้ง", "quality", lambda s: [python("-m", f"src.{m}") for m in
                                                    ("leakage_check", "duplicate_conflict_check", "feature_conflict_compare")]),
    ("ผล Leave-One-Attack-Out หลัก", "loao", build_loao),
    ("เทียบ RF กับ Hybrid ที่ FPR เท่ากัน", "matched", matched_fpr),
    ("กราฟผลหลัก", "plots", lambda s: python("-m", "src.plot_comparison")),
]


def run(args):
    state = load_state()
    if state is None:
        missing = [n for n in ("rf_model.pkl", "if_model.pkl", "selected_features.pkl", "test_split.pkl", "test_metrics.json",
                               LOAO.format("results", ""), LOAO.format("sweep", "")) if not os.path.exists(os.path.join(MODELS, n))]
        if missing:
            raise SystemExit(f"❌ ไม่พบไฟล์ใน models: {', '.join(missing)} — ยังไม่ได้เปลี่ยนอะไร")
        old_k = read_top_k()
        print(f"สำรองโมเดล ไฟล์ผล และ config.py ของ k = {old_k} ...")
        state = {"old_k": old_k, "backup": snapshot(f"k{old_k}"), "done": []}
        save_state(state)
    print(f"ชุดสำรอง: {state['backup']}")
    if args.k and state.get("k") not in (None, args.k):
        raise SystemExit(f"❌ เริ่มไว้ด้วย k = {state['k']} แล้ว — รัน python switch_k.py restore ก่อนเปลี่ยนค่า k")
    for i, (title, key, step) in enumerate(STEPS, 1):
        if key in state["done"]:
            print(f"[{i}/{len(STEPS)}] {title}: ทำแล้ว ข้าม")
            continue
        print(f"\n{'=' * 70}\n[{i}/{len(STEPS)}] {title}\n{'=' * 70}")
        step(state)
        if key == "select":
            state["k"] = args.k or load_json(os.path.join(MODELS, "k_selection.json"))["chosen_k"]
            state["k_source"] = "manual" if args.k else "validation"
        state["done"].append(key)
        save_state(state)
    pack(state)
    print(f"\n✅ การทดลองหลักใช้ k = {state['k']} แล้ว ขั้นต่อไป: python switch_k.py bench")


def serve():
    """เปิด app.py โดยตั้งค่าในโพรเซสนี้เอง: บน Windows ตัวแปรค่าว่างที่ส่งจาก PowerShell จะหายไป แล้ว app.py จะอ่าน .env แทน"""
    for name in BENCH_BLANK:
        os.environ[name] = ""
    sys.path.insert(0, BASE)
    runpy.run_path(os.path.join(BASE, "app.py"), run_name="__main__")


def bench(args):
    state = load_state()
    if state is None or "train" not in state["done"]:
        raise SystemExit("❌ รัน python switch_k.py run ให้เสร็จก่อน")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    password = secrets.token_urlsafe(16)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "FLASK_DEBUG": "0",
           "FLASK_HOST": "127.0.0.1", "FLASK_PORT": str(port), "SESSION_COOKIE_SECURE": "0", "ALERT_DIGEST_SEC": "60",
           "NIDS_DB_PATH": os.path.join(ARCHIVE, f"nids_bench_{stamp}.db"), "NIDS_ADMIN_PASSWORD": password,
           "NIDS_EMAIL": "admin@nids.local", "NIDS_PASSWORD": password}
    log_path = os.path.join(ARCHIVE, f"bench_server_{stamp}.log")
    with open(log_path, "w", encoding="utf-8") as log:
        server = subprocess.Popen([sys.executable, os.path.abspath(__file__), "_serve"], cwd=BASE, env=env,
                                  stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(180):
            time.sleep(1)
            with open(log_path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            if server.poll() is not None or "Running on" in text:
                break
        if server.poll() is not None or "Running on" not in text:
            raise SystemExit(f"❌ เปิดเซิร์ฟเวอร์วัดเวลาไม่สำเร็จ ดู {log_path}")
        if "LINE Alert: NOT CONFIGURED" not in text or "Email Notification: DISABLED" not in text:
            raise SystemExit("❌ LINE หรืออีเมลยังเปิดอยู่ — หยุดก่อนส่งคำขอ")
        print(f"เปิดเซิร์ฟเวอร์วัดเวลาที่พอร์ต {port} แล้ว (ฐานข้อมูลแยก ปิด LINE และอีเมล)")
        subprocess.run([sys.executable, "-m", "src.benchmark_e2e", "--url", f"http://127.0.0.1:{port}", "--n", str(args.n)],
                       cwd=BASE, env=env, check=True)
    finally:
        server.terminate()
        server.wait(timeout=30)
    if "bench" not in state["done"]:
        state["done"].append("bench")
        save_state(state)
    pack(state)


def pack(state):
    """รวมเฉพาะไฟล์ผล (ไม่มีโมเดล ฐานข้อมูล หรือ .env)"""
    with zipfile.ZipFile(RESULT_ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _dirs, names in os.walk(MODELS):
            for name in names:
                if name.endswith((".csv", ".json", ".png", ".txt")) and name != "e2e_benchmark_raw.csv":
                    path = os.path.join(folder, name)
                    z.write(path, os.path.relpath(path, BASE))
        z.writestr("switch_k.json", json.dumps({key: state.get(key) for key in ("old_k", "k", "k_source", "done")}, indent=2))
    print(f"📦 รวมไฟล์ผลไว้ที่ {RESULT_ZIP}")


def restore(_args):
    state = load_state()
    if state is None:
        raise SystemExit("❌ ไม่มีการเปลี่ยน k ที่ต้องย้อนกลับ")
    backup = state["backup"]
    if not os.path.exists(os.path.join(backup, "models", "rf_model.pkl")):
        raise SystemExit(f"❌ ไม่พบชุดสำรองที่ {backup} — ยังไม่ได้เปลี่ยนอะไร")
    kept = snapshot(f"k{state.get('k', read_top_k())}")
    print(f"เก็บชุดปัจจุบันไว้ที่ {kept}")
    old = os.path.join(backup, "models")
    for folder, _dirs, names in os.walk(MODELS):       # ลบไฟล์ที่เกิดหลังเปลี่ยน k (มีสำเนาใน kept แล้ว)
        for name in names:
            path = os.path.join(folder, name)
            if not os.path.exists(os.path.join(old, os.path.relpath(path, MODELS))):
                os.remove(path)
    shutil.copytree(old, MODELS, dirs_exist_ok=True)
    write_top_k(state["old_k"])
    if "train" in state["done"]:
        # หน้าเว็บอ้างอิงแถวล่าสุดของตาราง models จึงลงทะเบียนผลของชุดเดิมเป็นแถวล่าสุดอีกครั้ง
        from src.model_registry import register_evaluation
        ids, _db = register_evaluation(load_json(os.path.join(MODELS, "test_metrics.json")))
        print(f"ลงทะเบียนผลของ k = {state['old_k']} ในตาราง models: {ids}")
    os.remove(STATE)
    print(f"✅ กลับไปใช้ k = {state['old_k']} แล้ว เปิด app.py ใหม่ได้เลย")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="เปลี่ยนค่า k ของการทดลองหลัก และย้อนกลับ")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("--k", type=int, default=None, help="ใช้ค่า k นี้แทนค่าที่เลือกจาก Validation")
    p = sub.add_parser("bench")
    p.add_argument("--n", type=int, default=2000, help="จำนวนคำขอที่วัด")
    sub.add_parser("restore")
    sub.add_parser("_serve")
    args = ap.parse_args()
    if args.command == "_serve":
        serve()
    else:
        {"run": run, "bench": bench, "restore": restore}[args.command](args)


if __name__ == "__main__":
    main()
