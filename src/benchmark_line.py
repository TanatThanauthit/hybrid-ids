"""
วัดเวลาเรียก LINE Messaging API (push message) จริง ด้วยข้อความจำนวนน้อย

วิธีใช้ (รันจากโฟลเดอร์หลักของโปรเจกต์):
    python -m src.benchmark_line --n 10

ค่าที่ใช้:
  - อ่าน LINE_CHANNEL_ACCESS_TOKEN และ LINE_USER_ID จากตัวแปรสภาพแวดล้อม หรือจากไฟล์ .env ในโฟลเดอร์หลัก
  - สคริปต์ไม่แสดงโทเคนบนหน้าจอและไม่บันทึกโทเคนลงไฟล์ใดๆ
  - เรียก API แบบเดียวกับ send_line_alert ใน app.py (requests.post ใหม่ทุกครั้ง, timeout 5 วินาที)

ข้อความจะถูกส่งไปยัง LINE_USER_ID จริง และนับเป็นโควตาข้อความรายเดือนของบัญชี
จึงจำกัดไม่เกิน 30 ข้อความต่อครั้ง และหยุดทันทีเมื่อ LINE ตอบ 401/403/429
"""
import os
import sys
import time
import argparse
from datetime import datetime

import pandas as pd
import requests

from config import BASE_DIR, MODEL_DIR

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
APP_TIMEOUT_S = 5            # เท่ากับ timeout ใน send_line_alert ของ app.py
E2E_TARGET_MS = 1000
APP_LINE_WORKERS = 2         # เท่ากับ max_workers ของ line_executor ใน app.py
MAX_MESSAGES = 30
STOP_STATUSES = {401, 403, 429}
MAX_FAILURES = 3


def load_env():
    """โหลด .env ถ้ามี (ไม่ทับตัวแปรสภาพแวดล้อมที่ตั้งไว้แล้ว) — รองรับไฟล์ที่บันทึกแบบ UTF-8 มี BOM
    คืนค่า (พาธไฟล์ที่ตรวจ, พบไฟล์หรือไม่)"""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return path, False
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export "):]
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)
    return path, True


def mask(value):
    return f"{value[:1]}…{value[-4:]}" if len(value) > 6 else "***"


def run(args):
    if args.n < 1 or args.n > MAX_MESSAGES:
        raise SystemExit(f"❌ --n ต้องอยู่ระหว่าง 1 ถึง {MAX_MESSAGES} (เพื่อไม่ให้เปลืองโควตาข้อความของบัญชี)")

    env_path, found = load_env()
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
    user_id = os.environ.get("LINE_USER_ID", "")
    missing = [n for n, v in (("LINE_CHANNEL_ACCESS_TOKEN", token), ("LINE_USER_ID", user_id)) if not v]
    if missing:
        print("❌ ไม่พบค่าที่จำเป็น: " + ", ".join(missing))
        print(f"   ไฟล์ .env ที่ตรวจ: {env_path} -> {'พบไฟล์' if found else 'ไม่พบไฟล์'}")
        if not found:
            similar = [n for n in os.listdir(BASE_DIR) if n.lower().startswith(".env")]
            if similar:
                print(f"   พบไฟล์ชื่อใกล้เคียงในโฟลเดอร์เดียวกัน: {similar} (ต้องชื่อ .env พอดี ไม่มี .txt ต่อท้าย)")
        print("   รูปแบบที่ถูกต้อง (บรรทัดละค่า ไม่มีเว้นวรรครอบเครื่องหมาย = และไม่ต้องใส่เครื่องหมายคำพูด):")
        print("     LINE_CHANNEL_ACCESS_TOKEN=โทเคน")
        print("     LINE_USER_ID=Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
        raise SystemExit(1)

    print(f"จะส่งข้อความทดสอบ {args.n} ข้อความไปที่ LINE_USER_ID {mask(user_id)} (หน่วงระหว่างข้อความ {args.interval} วินาที)")
    if not args.yes and input("ยืนยันส่งจริง? (y/N): ").strip().lower() != "y":
        raise SystemExit("ยกเลิก — ไม่ได้ส่งข้อความ")

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    rows, failures = [], 0
    for i in range(1, args.n + 1):
        payload = {"to": user_id, "messages": [{"type": "text", "text": f"[ทดสอบ] NetSentry Security วัดเวลา LINE {i}/{args.n}"}]}
        t0 = time.perf_counter()
        body = ""
        try:
            r = requests.post(args.url, headers=headers, json=payload, timeout=APP_TIMEOUT_S)
            status, body = r.status_code, r.text[:200]
        except requests.exceptions.RequestException as e:
            status = type(e).__name__
        ms = (time.perf_counter() - t0) * 1000
        rows.append({"idx": i, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "status": status, "ms": round(ms, 2)})
        print(f"  [{i:>2}/{args.n}] {status}  {ms:7.1f} ms" + (f"  {body}" if status != 200 and body else ""))

        if status != 200:
            failures += 1
            if status in STOP_STATUSES or failures >= MAX_FAILURES:
                print("⚠️ หยุดทดสอบ: " + ("LINE ปฏิเสธคำขอ" if status in STOP_STATUSES else f"ล้มเหลวครบ {MAX_FAILURES} ครั้ง"))
                break
        if i < args.n:
            time.sleep(args.interval)

    df = pd.DataFrame(rows)
    ok = df[df["status"] == 200]
    print("\n" + "=" * 70)
    print(f"LINE push latency: สำเร็จ {len(ok)} / ทั้งหมด {len(df)} ข้อความ")
    print("=" * 70)

    if ok.empty:
        print("ไม่มีข้อความที่ส่งสำเร็จ จึงไม่มีสถิติเวลา — ตรวจโทเคนและ LINE_USER_ID (ต้องเพิ่มบอทเป็นเพื่อนก่อน)")
    else:
        s = ok["ms"]
        print(f"min={s.min():.1f}  mean={s.mean():.1f}  median={s.median():.1f}  p95={s.quantile(0.95):.1f}  max={s.max():.1f}  (ms)")
        print(f"(ตัวอย่างน้อย {len(ok)} ค่า P95 จึงใกล้เคียงค่าสูงสุด ควรอ้างค่า mean และ max)")
        print("\n--- ความหมายต่อระบบ ---")
        print(f"1) ถ้าเรียกแบบ synchronous ในคำขอเดียวกับการตรวจจับ: LINE ช้าสุด {s.max():.0f} ms = "
              f"{s.max() / E2E_TARGET_MS * 100:.0f}% ของเป้า E2E {E2E_TARGET_MS} ms (ยังไม่รวมเวลาส่วนอื่น) "
              f"และกรณีเลวร้ายสุดตาม timeout = {APP_TIMEOUT_S * 1000:,} ms")
        rate = APP_LINE_WORKERS / (s.mean() / 1000)
        print(f"2) แบบส่งเบื้องหลัง (ThreadPoolExecutor {APP_LINE_WORKERS} เธรด ตาม app.py): ส่งต่อเนื่องได้ประมาณ {rate:.1f} ข้อความ/วินาที "
              f"ถ้าแจ้งเตือนเข้าเร็วกว่านี้ คิวจะค้าง (ไม่กระทบเวลาตอบสนอง แต่การแจ้งเตือนจะล่าช้า)")

    os.makedirs(MODEL_DIR, exist_ok=True)
    out = os.path.join(MODEL_DIR, "line_latency.csv")
    df.to_csv(out, index=False)
    print(f"\n✅ บันทึกผลที่ {out} (ไม่มีโทเคนในไฟล์)")
    print("=" * 70)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="วัดเวลาเรียก LINE push API จริง")
    p.add_argument("--n", type=int, default=10, help=f"จำนวนข้อความทดสอบ (1-{MAX_MESSAGES}, ค่าเริ่มต้น 10)")
    p.add_argument("--interval", type=float, default=1.0, help="หน่วงระหว่างข้อความ (วินาที)")
    p.add_argument("--yes", action="store_true", help="ข้ามการถามยืนยัน")
    p.add_argument("--url", default=LINE_PUSH_URL, help=argparse.SUPPRESS)   # สำหรับทดสอบกับเซิร์ฟเวอร์จำลองเท่านั้น
    return p.parse_args(argv)


if __name__ == "__main__":
    run(parse_args())
