"""
วัด End-to-End Latency ของระบบจริงผ่าน HTTP: เรียก /api/simulate_traffic ซ้ำหลายครั้งหลังล็อกอิน

วิธีใช้ (เปิด app.py ค้างไว้อีกหน้าต่างหนึ่งก่อน แล้วรันจากโฟลเดอร์หลักของโปรเจกต์):
    python -m src.benchmark_e2e --n 2000

ค่าที่วัด:
  - client_rtt_ms   เวลาไป-กลับจริงฝั่งผู้เรียก (นับตั้งแต่ส่งคำขอจนได้รับผลครบ) ใช้เทียบเป้า E2E <= 1000 ms
  - ml_ms           เวลาประมวลผลของโมเดล (รวมการสุ่ม flow จากชุดข้อมูลของโหมดจำลอง) ใช้เทียบเป้า <= 750 ms
  - result_ms / db_ms / noti_ms / server_e2e_ms  ตามที่ app.py วัดและส่งกลับมา
  - overhead_ms     = client_rtt_ms - server_e2e_ms (HTTP, session, jsonify, การบันทึก latency_logs ฯลฯ)

ข้อควรระวัง:
  - สคริปต์นี้ทำให้ app.py เขียนข้อมูลลง incident_logs, notifications, latency_logs
    ควรรันเซิร์ฟเวอร์กับฐานข้อมูลแยกสำหรับทดสอบ เช่น  $env:NIDS_DB_PATH = "D:\\hybrid-ids\\nids_bench.db"
  - ถ้าตั้ง LINE_CHANNEL_ACCESS_TOKEN / LINE_USER_ID ไว้ จะมีการส่งข้อความ LINE จริงทุกครั้งที่เจอ High
    (หลายพันข้อความ) จึงแนะนำให้ไม่ตั้งค่า LINE ระหว่างรันสคริปต์นี้ และวัดเวลาเรียก LINE แยกด้วยตัวอย่างจำนวนน้อย
"""
import os
import sys
import time
import argparse
import getpass

import numpy as np
import pandas as pd
import requests

from config import MODEL_DIR

PROCESSING_TARGET_MS = 750
E2E_TARGET_MS = 1000

STAGE_COLS = ["ml_ms", "result_ms", "db_ms", "noti_ms", "server_e2e_ms", "client_rtt_ms", "overhead_ms"]


def login(session, base_url, email, password):
    try:
        r = session.post(f"{base_url}/login", json={"email": email, "password": password}, timeout=10)
    except requests.exceptions.ConnectionError:
        raise SystemExit(f"❌ เชื่อมต่อ {base_url} ไม่ได้ — ตรวจสอบว่ารัน app.py ค้างไว้อยู่")
    try:
        ok = r.status_code == 200 and r.json().get("success")
    except ValueError:
        ok = False
    if not ok:
        raise SystemExit(f"❌ ล็อกอินไม่สำเร็จ (HTTP {r.status_code}): {r.text[:200]}")


def call_once(session, url, timeout):
    t0 = time.perf_counter()
    r = session.post(url, timeout=timeout)   # /api/simulate_traffic รับเฉพาะ POST
    rtt_ms = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    return rtt_ms, r.json()


def to_row(rtt_ms, d):
    server_e2e = float(d["server_e2e_time_ms"])
    return {
        "client_rtt_ms": rtt_ms,
        "ml_ms": float(d["ml_processing_time_ms"]),
        "result_ms": float(d["result_processing_time_ms"]),
        "db_ms": float(d["database_logging_time_ms"]),
        "noti_ms": float(d["notification_time_ms"]),
        "server_e2e_ms": server_e2e,
        "overhead_ms": rtt_ms - server_e2e,
        "detection_type": d.get("detection_type", ""),
        "risk_level": d.get("risk_level", ""),
    }


def describe(series):
    return {
        "mean": float(series.mean()),
        "median": float(series.median()),
        "p95": float(series.quantile(0.95)),
        "p99": float(series.quantile(0.99)),
        "max": float(series.max()),
    }


def run(args):
    email = args.email or os.environ.get("NIDS_EMAIL") or input("อีเมลผู้ดูแลระบบ: ").strip()
    password = os.environ.get("NIDS_PASSWORD") or getpass.getpass("รหัสผ่าน: ")

    base_url = args.url.rstrip("/")
    endpoint = f"{base_url}/api/simulate_traffic"
    session = requests.Session()
    login(session, base_url, email, password)
    print(f"✅ ล็อกอินสำเร็จ — ทดสอบ {endpoint}")

    print(f"⏳ Warm-up {args.warmup} ครั้ง (ไม่นำมาคำนวณ)...")
    for _ in range(args.warmup):
        call_once(session, endpoint, args.timeout)

    print(f"⏳ วัดผลจริง {args.n:,} ครั้ง...")
    rows, errors = [], 0
    for i in range(1, args.n + 1):
        try:
            rtt_ms, data = call_once(session, endpoint, args.timeout)
            rows.append(to_row(rtt_ms, data))
        except (requests.exceptions.RequestException, ValueError, KeyError) as e:
            errors += 1
            print(f"   ⚠️ คำขอที่ {i} ผิดพลาด: {type(e).__name__}: {e}")
        if args.interval > 0:
            time.sleep(args.interval)
        if i % 500 == 0:
            print(f"   ... {i:,}/{args.n:,}")

    if not rows:
        raise SystemExit("❌ ไม่มีคำขอที่สำเร็จเลย")
    df = pd.DataFrame(rows)

    # ---- สรุปผล ----
    print("\n" + "=" * 86)
    print(f"E2E Latency Benchmark: สำเร็จ {len(df):,} / ผิดพลาด {errors:,} คำขอ")
    print("=" * 86)

    summary = pd.DataFrame({c: describe(df[c]) for c in STAGE_COLS}).T
    summary.index.name = "stage"
    print(summary.round(2).to_string())

    n = len(df)
    ml_pass = (df["ml_ms"] <= PROCESSING_TARGET_MS).mean()
    srv_pass = (df["server_e2e_ms"] <= E2E_TARGET_MS).mean()
    rtt_pass = (df["client_rtt_ms"] <= E2E_TARGET_MS).mean()
    print("\n--- สัดส่วนคำขอที่อยู่ในเป้าหมาย ---")
    print(f"ประมวลผลโมเดล (ml_ms) <= {PROCESSING_TARGET_MS} ms : {ml_pass * 100:.2f}%")
    print(f"Server E2E (server_e2e_ms) <= {E2E_TARGET_MS} ms : {srv_pass * 100:.2f}%")
    print(f"E2E ฝั่งผู้เรียก (client_rtt_ms) <= {E2E_TARGET_MS} ms : {rtt_pass * 100:.2f}%   <- ใช้ตัวเลขนี้รายงาน")

    print("\n--- client_rtt_ms แยกตามระดับความเสี่ยง (High จะมีการบันทึก DB + แจ้งเตือน) ---")
    by_risk = df.groupby("risk_level")["client_rtt_ms"].agg(
        count="count", mean="mean", median="median",
        p95=lambda s: s.quantile(0.95), max="max",
    )
    print(by_risk.round(2).to_string())

    print("\n--- client_rtt_ms แยกตามประเภทการตรวจจับ ---")
    by_det = df.groupby("detection_type")["client_rtt_ms"].agg(
        count="count", mean="mean", median="median",
        p95=lambda s: s.quantile(0.95), max="max",
    )
    print(by_det.round(2).to_string())

    print("\nหมายเหตุ:")
    print(" - server_e2e_ms ไม่รวมเวลาบันทึก latency_logs และ HTTP จึงต่ำกว่า client_rtt_ms เสมอ")
    print(" - ถ้าฝั่งเซิร์ฟเวอร์ไม่ได้ตั้งค่า LINE noti_ms จะไม่รวมเวลาเรียก LINE API จริง ควรวัดแยกด้วยตัวอย่างจำนวนน้อย")
    print(" - ml_ms รวมการสุ่ม flow จากชุดข้อมูลของโหมดจำลอง ซึ่งไม่มีในการใช้งานจริง")

    # ---- บันทึกผล ----
    os.makedirs(MODEL_DIR, exist_ok=True)
    raw_path = os.path.join(MODEL_DIR, "e2e_benchmark_raw.csv")
    sum_path = os.path.join(MODEL_DIR, "e2e_benchmark_summary.csv")
    df.to_csv(raw_path, index=False)
    summary.to_csv(sum_path)
    print(f"\n✅ บันทึกผลที่ {raw_path} และ {sum_path}")
    print("=" * 86)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="วัด E2E latency ของ /api/simulate_traffic")
    p.add_argument("--url", default="http://127.0.0.1:5000", help="ที่อยู่เซิร์ฟเวอร์ (ค่าเริ่มต้น http://127.0.0.1:5000)")
    p.add_argument("--email", default=None, help="อีเมลผู้ดูแลระบบ (หรือกำหนดด้วยตัวแปร NIDS_EMAIL)")
    p.add_argument("--n", type=int, default=2000, help="จำนวนคำขอที่วัดผล (ค่าเริ่มต้น 2000)")
    p.add_argument("--warmup", type=int, default=50, help="จำนวนคำขอ warm-up ที่ไม่นับผล")
    p.add_argument("--interval", type=float, default=0.0, help="หน่วงระหว่างคำขอ (วินาที) ค่าเริ่มต้น 0 = ยิงต่อเนื่อง")
    p.add_argument("--timeout", type=float, default=10.0, help="timeout ต่อคำขอ (วินาที)")
    return p.parse_args(argv)


if __name__ == "__main__":
    run(parse_args())
