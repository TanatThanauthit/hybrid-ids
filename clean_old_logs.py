import sqlite3, os, time
DB = os.environ.get("TEST_DB", r"D:\hybrid-ids\nids.db")
CUTOFF = "2026-11-29"          # ลบเฉพาะแถวที่เวลาน้อยกว่าวันนี้ (ข้อมูลของ 28 พ.ย. และก่อนหน้า)
TABLES = [("latency_logs", "timestamp"), ("incident_logs", "timestamp"), ("notifications", "sent_at")]

backup = os.path.join(os.path.dirname(DB), "nids_backup_" + time.strftime("%Y%m%d_%H%M%S") + ".db")
src = sqlite3.connect(DB)
dst = sqlite3.connect(backup)
src.backup(dst)                  # สำรองก่อนทุกอย่าง (ถูกต้องแม้ฐานข้อมูลอยู่ในโหมด WAL)
dst.close()
print("สำรองแล้ว:", backup, os.path.getsize(backup), "bytes")

def counts(tag):
    print(tag, {t: src.execute(f"select count(*) from {t}").fetchone()[0] for t, _ in TABLES})

counts("ก่อนล้าง :")
with src:                        # ทำทั้งหมดในทรานแซกชันเดียว ผิดพลาดแล้วย้อนกลับเอง
    for t, col in TABLES:
        n = src.execute(f"delete from {t} where {col} < ?", (CUTOFF,)).rowcount
        print(f"  ลบจาก {t}: {n} แถว")
counts("หลังล้าง :")
orph = src.execute("select count(*) from notifications where incident_id is not null and incident_id not in (select id from incident_logs)").fetchone()[0]
print("notifications ที่อ้างถึง incident ซึ่งไม่มีแล้ว:", orph)
print("integrity_check:", src.execute("pragma integrity_check").fetchone()[0])
src.close()
