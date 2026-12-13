"""รีเซ็ตรหัสผ่าน (หรือสร้างบัญชีใหม่) ของผู้ดูแลระบบใน nids.db โดยไม่ลบข้อมูลอื่น

วางไฟล์นี้ไว้โฟลเดอร์เดียวกับ app.py แล้วรัน:  python reset_admin.py
ใช้ที่อยู่ฐานข้อมูลชุดเดียวกับ app.py (NIDS_DB_PATH หรือ nids.db ข้าง app.py)
"""
import os
import sqlite3
import sys
import time
import getpass

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.abspath(os.environ.get("NIDS_DB_PATH", os.path.join(BASE_DIR, "nids.db")))


def main():
    print(f"Database: {DB_PATH}")
    if not os.path.exists(DB_PATH):
        print("❌ ไม่พบไฟล์ฐานข้อมูล (ยังไม่เคยรัน app.py ในโฟลเดอร์นี้ หรือกำหนด NIDS_DB_PATH ไว้ที่อื่น)")
        return 1

    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT admin_id, username, email, created_at FROM admins ORDER BY admin_id"
        ).fetchall()
    except sqlite3.OperationalError as e:
        print(f"❌ อ่านตาราง admins ไม่ได้: {e}")
        return 1

    print(f"\nบัญชีผู้ดูแลที่มีอยู่ ({len(rows)} บัญชี):")
    for r in rows:
        print(f"  [{r['admin_id']}] {r['username']} <{r['email']}>  สร้างเมื่อ {r['created_at']}")
    if not rows:
        print("  (ไม่มีบัญชี — เริ่ม app.py ใหม่จะสร้าง admin@nids.local / admin1234 ให้อัตโนมัติ หรือสร้างด้านล่าง)")

    email = input("\nอีเมลที่ต้องการรีเซ็ตรหัสผ่าน (ถ้าไม่มีในรายการ จะสร้างบัญชีใหม่): ").strip().lower()
    if not email:
        print("ยกเลิก")
        return 1

    password = getpass.getpass("รหัสผ่านใหม่ (อย่างน้อย 8 ตัวอักษร): ")
    if len(password) < 8:
        print("❌ รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร")
        return 1
    if password != getpass.getpass("ยืนยันรหัสผ่านใหม่: "):
        print("❌ รหัสผ่านไม่ตรงกัน")
        return 1

    pw_hash = generate_password_hash(password)
    exists = conn.execute("SELECT admin_id FROM admins WHERE email = ?", (email,)).fetchone()
    if exists:
        conn.execute("UPDATE admins SET password_hash = ? WHERE email = ?", (pw_hash, email))
        conn.commit()
        print(f"✅ รีเซ็ตรหัสผ่านของ {email} แล้ว")
    else:
        username = input("ชื่อผู้ใช้สำหรับบัญชีใหม่: ").strip() or email.split("@")[0]
        try:
            conn.execute(
                "INSERT INTO admins (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (username, email, pw_hash, time.strftime('%Y-%m-%d %H:%M:%S')),
            )
            conn.commit()
            print(f"✅ สร้างบัญชี {email} แล้ว")
        except sqlite3.IntegrityError:
            print("❌ ชื่อผู้ใช้นี้มีอยู่แล้ว ลองใหม่ด้วยชื่ออื่น")
            return 1
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
