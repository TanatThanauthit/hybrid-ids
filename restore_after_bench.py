"""
กู้ฐานข้อมูลใช้งานจริงหลังทดสอบ benchmark:
  สร้าง nids.db ใหม่จากสำเนาของ nids_bench_new.db แล้วลบเฉพาะแถวที่เกิดตั้งแต่ CUTOFF เป็นต้นไป (แถวของ benchmark)
  - ไม่แก้ nids_bench_new.db (เก็บไว้เป็นหลักฐานข้อมูลทดสอบ)
  - ไม่แตะตาราง admins และ models
  - ไม่ทำงานถ้า nids.db มีอยู่แล้ว (กันทับข้อมูล)
รันหลังหยุดเซิร์ฟเวอร์และปิดแท็บ Live Monitoring แล้ว
"""
import os
import sqlite3
import sys

FOLDER = os.environ.get("TEST_DIR", r"D:\hybrid-ids")
SRC = os.path.join(FOLDER, "nids_bench_new.db")
DST = os.path.join(FOLDER, "nids.db")
CUTOFF = "2026-11-29 13:00:00"       # แถวของ benchmark เริ่มที่ 13:03 ส่วนข้อมูลก่อนหน้าสิ้นสุดที่ 12:50
TABLES = [("latency_logs", "timestamp"), ("incident_logs", "timestamp"), ("notifications", "sent_at")]
EXPECTED = {"latency_logs": 32, "incident_logs": 4, "notifications": 44}   # ตัวเลขหลังล้างข้อมูล 28 พ.ย. ก่อนทดสอบ

if not os.path.exists(SRC):
    sys.exit(f"❌ ไม่พบ {SRC}")
if os.path.exists(DST):
    sys.exit(f"❌ มี {DST} อยู่แล้ว — หยุดเพื่อไม่ให้ทับข้อมูล (ตรวจว่าเซิร์ฟเวอร์ปิดอยู่ และดูขนาดไฟล์ก่อน)")

src = sqlite3.connect(SRC)
dst = sqlite3.connect(DST)
src.backup(dst)                       # สำเนาที่สอดคล้องกัน (รองรับโหมด WAL)
src.close()
print("สร้าง", DST, "จากสำเนาของ", os.path.basename(SRC))

def counts():
    return {t: dst.execute(f"select count(*) from {t}").fetchone()[0] for t, _ in TABLES}

print("ก่อนลบ  :", counts())
with dst:                             # ทรานแซกชันเดียว: ผิดพลาดแล้วย้อนกลับเอง
    for t, col in TABLES:
        n = dst.execute(f"delete from {t} where {col} >= ?", (CUTOFF,)).rowcount
        print(f"  ลบแถวของ benchmark จาก {t}: {n}")
after = counts()
print("หลังลบ  :", after)
print("ตรงกับที่คาด (32/4/44):", after == EXPECTED)
print("admins  :", dst.execute("select admin_id, username, email from admins").fetchall())
print("integrity_check:", dst.execute("pragma integrity_check").fetchone()[0])
dst.close()
