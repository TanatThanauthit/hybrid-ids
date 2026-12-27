# Hybrid NIDS — ระบบตรวจจับการบุกรุกเครือข่ายแบบผสมด้วย Random Forest และ Isolation Forest

ต้นแบบห้องปฏิบัติการของระบบตรวจจับการบุกรุกเครือข่ายที่ตรวจจับได้ทั้งการโจมตีที่รู้จัก (Known Attack) และความผิดปกติที่ยังไม่เคยพบ (Unknown Attack) โดยส่งทุก flow ผ่าน **Random Forest (RF)** ก่อน หาก RF ตัดสินว่าเป็นทราฟฟิกปกติ จึงส่งต่อให้ **Isolation Forest (IF)** ตรวจซ้ำอีกชั้น (Cascade RF → IF) ประเมินความเสี่ยงเป็น 10 / 60 / 90 บันทึกเหตุการณ์ลง SQLite แจ้งเตือนเหตุการณ์ระดับ High ผ่าน LINE และอีเมล และสรุป Unknown Anomaly ระดับ Medium ทางอีเมลแยกอีกฉบับ พร้อมเว็บแดชบอร์ดสำหรับผู้ดูแลระบบ

- **ชุดข้อมูล:** CICIDS2017
- **ผู้จัดทำ:** ธนัช ทานอุทิศ · อังคณา กันจินะ — สาขาวิชาเทคโนโลยีสารสนเทศ มหาวิทยาลัยพะเยา

> **ขอบเขตของต้นแบบ:** ระบบ *เล่นซ้ำ (replay)* ข้อมูลชุดทดสอบของ CICIDS2017 ที่สกัดคุณลักษณะไว้แล้ว **ไม่ได้ดักจับแพ็กเก็ตจริง** ที่อยู่ IP พอร์ต และโปรโตคอลที่แสดงบนหน้าเว็บเป็นค่าจำลองที่สุ่มสร้างขึ้น และระบบ **ไม่บล็อก IP อัตโนมัติ** (ให้เพียงคำแนะนำรับมือแก่ผู้ดูแล)

---

## 1. สถาปัตยกรรมโดยย่อ

```
test_split.pkl (Test set 20%, 40 คุณลักษณะ)
        │  เล่นซ้ำทีละ flow (เบราว์เซอร์เรียก POST /api/simulate_traffic)
        ▼
  Random Forest (multi-class)  ── P(โจมตี) = 1 − P(BENIGN) > 0.5 ?
        │ ใช่ → Known Attack (ระบุชนิดโจมตีจากคลาสที่มีความน่าจะเป็นสูงสุด)
        │ ไม่ใช่
        ▼
  Isolation Forest (ฝึกเฉพาะทราฟฟิกปกติ)  ── คะแนนต่ำกว่า offset ? → Unknown Anomaly
        │ ไม่ใช่ → Normal
        ▼
  Risk Assessment (Low 10 / Medium 60 / High 90)
        ▼
  SQLite (incident_logs, latency_logs, notifications, models, admins)
        ▼
  High (รวม Unknown ที่ได้ High) → อีเมลสรุปยอดทุก 60 วินาที
                                 → LINE เมื่อพบชนิดใหม่ (ภายในประมาณ 1 นาที) ชนิดเดิมสรุปซ้ำทุก 30 นาที
  Unknown ระดับ Medium            → อีเมลสรุปแยกทุก 15 นาที (ไม่ส่ง LINE)
  Known Attack ระดับ Medium       → บันทึกอย่างเดียว ไม่แจ้งเตือน
```

**เกณฑ์ความเสี่ยง** (`src/risk_assessment.py`): ปกติ = Low (10) · Known Attack ชนิดรุนแรง (DDoS, DoS ทุกแบบ, Heartbleed, Infiltration, Bot) = High (90) · Known Attack อื่น = Medium (60) · Unknown Anomaly = High ถ้าคะแนนความผิดปกติ ≥ 0.75 ไม่เช่นนั้น Medium

## 2. โครงสร้างโฟลเดอร์

```
D:\hybrid-ids
├─ app.py                  เว็บแดชบอร์ด (Flask) + REST API + ระบบแจ้งเตือน
├─ hybrid_engine.py        ตัวตรวจจับ Cascade RF → IF
├─ main_train.py           ฝึกโมเดลและประเมินผลบน Test set
├─ config.py               ค่าคงที่ (พารามิเตอร์โมเดล, SMOTE, งบ FPR ของ IF, เส้นทางไฟล์)
├─ vendor_assets.py        ดาวน์โหลด Chart.js และฟอนต์ไว้ใน static\ (ใช้ออฟไลน์ได้)
├─ requirements.txt
├─ .env                    ค่าลับและการตั้งค่า (ห้ามนำขึ้นระบบควบคุมเวอร์ชันหรือส่งต่อ)
├─ data\                   ไฟล์ CSV ของ CICIDS2017
├─ models\                 โมเดล (.pkl) และไฟล์ผลการทดลอง (.json / .csv)
├─ src\                    โมดูลประมวลผลข้อมูล/ฝึกโมเดล และสคริปต์การทดลอง
├─ templates\              หน้าเว็บ (Jinja2)
└─ static\                 css, js, vendor (Chart.js), fonts
```

## 3. การติดตั้ง

ต้องใช้ Python 3.12 (เวอร์ชันที่ทดสอบแล้ว) บน Windows PowerShell (Python 3.13 ไม่มี numpy 1.26.4 แบบสำเร็จรูป จึงติดตั้งไม่ผ่านหรือใช้เวลานานมาก) ตรวจด้วย `python --version`

```powershell
cd D:\hybrid-ids
python -m pip install -r requirements.txt
```

> ไฟล์โมเดล `.pkl` ผูกกับเวอร์ชันของ scikit-learn ที่ใช้ฝึก ควรติดตั้งเวอร์ชันตาม `requirements.txt` เมื่อใช้ไฟล์โมเดลที่ส่งมาพร้อมโปรเจกต์

### 3.1 เตรียมข้อมูล

ดาวน์โหลด CICIDS2017 (ไฟล์ CSV แบบ MachineLearningCVE) วางไว้ในโฟลเดอร์ `data\`

### 3.2 ตั้งค่า `.env`

สร้างไฟล์ `.env` ที่โฟลเดอร์หลัก (ดูตัวอย่างชื่อตัวแปรใน `.env.example` และห้ามใส่ค่าจริงในตัวอย่าง)

| ตัวแปร | ความหมาย | ค่าเริ่มต้น |
|---|---|---|
| `FLASK_SECRET_KEY` | กุญแจเซ็น session (ควรยาว ≥ 32 ตัวอักษร สร้างด้วย `python -c "import secrets; print(secrets.token_hex(32))"`) | สุ่มใหม่ทุกครั้งที่เริ่ม (session เดิมหลุด) |
| `NIDS_ADMIN_PASSWORD` | รหัสผ่านแอดมินคนแรก (≥ 8 ตัวอักษร) ใช้เฉพาะตอนฐานข้อมูลยังไม่มีแอดมิน | สุ่มและแสดงครั้งเดียวในหน้าต่างคำสั่ง |
| `NIDS_DB_PATH` | ที่อยู่ไฟล์ฐานข้อมูล SQLite | `nids.db` ในโฟลเดอร์หลัก |
| `LINE_CHANNEL_ACCESS_TOKEN`, `LINE_USER_ID` | LINE Messaging API (ถ้าไม่ตั้ง จะไม่ส่ง LINE) | — |
| `ALERT_DIGEST_SEC` | รอบรวมเหตุการณ์ระดับ High (วินาที): อีเมลสรุปยอดส่งทุกรอบที่มีเหตุการณ์ และ LINE แจ้งชนิดการโจมตีใหม่เมื่อจบรอบ (0 = ปิด ส่งทีละเหตุการณ์แบบเดิม) | `60` |
| `LINE_REPEAT_SEC` | ชนิดการโจมตีเดิมที่ยังเกิดต่อเนื่อง สรุปทาง LINE ซ้ำได้ไม่ถี่กว่ากี่วินาที (0 = ส่ง LINE ทุกรอบสรุปยอด) ตอนสาธิตลดได้ เช่น `120` | `1800` |
| `UNKNOWN_DIGEST_SEC` | Unknown Anomaly ระดับ Medium รวมเป็นอีเมลสรุปแยกทุกกี่วินาที (0 = ไม่แจ้ง) | `900` |
| `LINE_COOLDOWN_SEC` | ใช้เมื่อ `ALERT_DIGEST_SEC=0`: ชนิดโจมตีเดียวกันส่ง LINE ซ้ำได้ไม่เกิน 1 ข้อความต่อช่วงนี้ (0 = ไม่จำกัด) | `60` |
| `LINE_MAX_PER_DAY` | เพดานข้อความ LINE ต่อวัน (นับข้อความสรุปยอดด้วย) (0 = ไม่จำกัด) | `10` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_SSL` | เซิร์ฟเวอร์ส่งอีเมล | `smtp.gmail.com`, `587`, `0` |
| `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | บัญชีผู้ส่ง (จำเป็นต่อการยืนยันอีเมลและรีเซ็ตรหัสผ่าน) | — |
| `EMAIL_TO` | ผู้รับอีเมลแจ้งเตือนเหตุการณ์ High และอีเมลสรุป Unknown ระดับ Medium (คั่นหลายคนด้วย `,`) | — |
| `EMAIL_COOLDOWN_SEC` | ใช้เมื่อ `ALERT_DIGEST_SEC=0`: ชนิดโจมตีเดียวกันส่งอีเมลซ้ำได้ไม่เกิน 1 ฉบับต่อช่วงนี้ | `60` |
| `APP_BASE_URL` | ที่อยู่เว็บที่ใช้สร้างลิงก์ในอีเมล (ถ้าเปิดจากเครื่องอื่น) | ใช้ได้เฉพาะ localhost |
| `SESSION_COOKIE_SECURE`, `SESSION_LIFETIME_HOURS` | ตั้ง `1` เมื่อใช้ HTTPS · อายุ session | `0`, `8` |
| `FLASK_HOST`, `FLASK_PORT`, `FLASK_DEBUG` | ที่อยู่/พอร์ต/โหมดดีบัก (ปฏิเสธการเริ่มถ้าเปิดดีบักร่วมกับ host ที่ไม่ใช่ localhost) | `127.0.0.1`, `5000`, `0` |

### 3.3 (ทางเลือก) ใช้งานออฟไลน์

```powershell
python vendor_assets.py
```

ดาวน์โหลด Chart.js และฟอนต์ไว้ใน `static\vendor\` และ `static\fonts\` ระบบจะใช้ไฟล์ในเครื่องแทน CDN อัตโนมัติ (ถ้าไม่รัน ระบบใช้ CDN)

## 4. ฝึกโมเดล

```powershell
python main_train.py
```

ขั้นตอน: โหลดและทำความสะอาดข้อมูล (ตัดคอลัมน์ที่เสี่ยงต่อการรั่วไหล, ลบ NaN/inf และแถวซ้ำ) → แบ่ง Train/Validation/Test 60:20:20 แบบ stratified → เลือก Top-40 คุณลักษณะจากชุด Train → SMOTE เฉพาะ Train → ฝึก RF แบบ multi-class → ฝึก IF เฉพาะทราฟฟิกปกติ และเลือกค่า contamination จาก Validation (ค่ามากที่สุดที่ Hybrid FPR ไม่เกินงบใน `config.py`) → ประเมินบน Test set

ผลลัพธ์ในโฟลเดอร์ `models\`: `rf_model.pkl`, `if_model.pkl`, `selected_features.pkl`, `test_split.pkl`, `test_metrics.json`, `if_contamination.json` และลงทะเบียนผลในตาราง `models` ของฐานข้อมูล

ปรับเฉพาะ IF โดยไม่ฝึก RF ใหม่: `python -m src.refit_if --dry-run` (ดูตาราง) หรือ `python -m src.refit_if --budget 0.01`

## 5. เริ่มใช้งานเว็บแดชบอร์ด

```powershell
python app.py
```

เปิด <http://127.0.0.1:5000> เข้าสู่ระบบด้วยอีเมล `admin@nids.local` (ครั้งแรกที่เริ่ม ระบบสร้างบัญชีนี้ และแสดงรหัสผ่านที่สุ่มให้ครั้งเดียวในหน้าต่างคำสั่ง หรือใช้ค่าจาก `NIDS_ADMIN_PASSWORD`) แล้วเปลี่ยนรหัสผ่านที่หน้าโปรไฟล์

ตอนเริ่มระบบจะแสดงสถานะ (banner): โมเดลและข้อมูล Replay พร้อมหรือไม่, LINE/อีเมลตั้งค่าแล้วหรือไม่, ค่าขีดจำกัดการส่ง, และคำเตือนด้านความปลอดภัย (เช่น ยังไม่ตั้ง `FLASK_SECRET_KEY` หรือยังใช้รหัสผ่านเริ่มต้น `admin1234`)

### หน้าเว็บ

ธีมเริ่มต้นเป็นสีขาวแดง กดปุ่มรูปพระจันทร์/ดวงอาทิตย์ที่แถบบน (หรือมุมขวาบนของหน้าเข้าสู่ระบบ) เพื่อสลับธีมมืด ระบบจำค่าไว้ในเบราว์เซอร์นั้น สีทั้งหมดกำหนดเป็นตัวแปรที่ต้นไฟล์ `static\css\style.css` ในพื้นที่เนื้อหา สีแดงใช้กับการโจมตีหรือความล้มเหลว และป้ายพื้นแดงทึบใช้กับความเสี่ยงระดับ High เท่านั้น

| หน้า | หน้าที่ |
|---|---|
| ภาพรวมระบบ | ตัวเลขสะสมจากฐานข้อมูล กราฟทราฟฟิกตามผลการจำแนก สัดส่วนผลการตรวจจับ |
| ทราฟฟิกสด | โฟลว์ที่ผ่านการตรวจจับ ค่า RF/IF score เวลาตอบสนอง และบันทึกการทำงานของ Detection Engine |
| บันทึกเหตุการณ์ | กรอง/ค้นหา/แบ่งหน้าจากเซิร์ฟเวอร์ ดูรายละเอียดและคำแนะนำรับมือ 14 ชนิด ส่งออก CSV ตามตัวกรอง |
| ประวัติแจ้งเตือน | แยกตาม LINE/Email พร้อมสถานะการส่งและปุ่มส่งซ้ำ |
| ฝึกโมเดล | การตั้งค่าที่ใช้ฝึกและผลบน Test set (อ่านจากไฟล์ผลจริง; การฝึกทำด้วยคำสั่ง `main_train.py`) |
| ตั้งค่า / โปรไฟล์ | สถานะ LINE/อีเมลและขีดจำกัด, ความเร็วทราฟฟิกจำลอง, จัดการบัญชี (สร้างบัญชีใหม่ต้องยืนยันอีเมล, เปลี่ยนอีเมลต้องยืนยันที่อีเมลใหม่) |

### การแจ้งเตือน

| เหตุการณ์ | LINE | อีเมล |
|---|---|---|
| High (Known Attack ชนิดรุนแรง และ Unknown ที่คะแนน ≥ 0.75) | แจ้งเมื่อพบชนิดใหม่เมื่อจบรอบ `ALERT_DIGEST_SEC` ชนิดเดิมสรุปซ้ำไม่ถี่กว่า `LINE_REPEAT_SEC` | สรุปยอดทุก `ALERT_DIGEST_SEC` |
| Unknown ระดับ Medium | ไม่ส่ง | สรุปแยกทุก `UNKNOWN_DIGEST_SEC` หัวข้อ "พบพฤติกรรมน่าสงสัย ควรตรวจสอบ" |
| Known Attack ระดับ Medium (PortScan, Brute Force, Web Attack) | ไม่ส่ง | ไม่ส่ง (บันทึกในฐานข้อมูลและแสดงบนแดชบอร์ด) |

- **ชนิดใหม่ทาง LINE** คือชนิดการโจมตีที่ยังไม่เคยแจ้ง หรือแจ้งครั้งล่าสุดผ่านมาแล้วอย่างน้อย `LINE_REPEAT_SEC` ถ้าหยุดแล้วกลับมาก่อนครบเวลานี้ ถือเป็นชนิดเดิมและรวมไว้ในข้อความครั้งถัดไป ทุกครั้งที่ส่ง LINE จะรวมเหตุการณ์ของทุกชนิดที่ค้างอยู่ไว้ในข้อความเดียว
- **เพดาน LINE ต่อวัน** (`LINE_MAX_PER_DAY`) เมื่อครบแล้วข้อความ LINE จะถูกข้ามและบันทึกในประวัติแจ้งเตือนเป็นสถานะ "ข้าม" (กดส่งซ้ำเองได้) แต่อีเมลยังส่งต่อ
- **ส่ง LINE ไม่สำเร็จ** ข้อความสรุปจะถูกลองส่งใหม่ในรอบถัดไป รวมไม่เกิน 3 ครั้ง หลังจากนั้นบันทึกเป็น "ล้มเหลว" และกดส่งซ้ำเองได้ ส่วนอีเมลไม่มีการส่งซ้ำอัตโนมัติ
- ข้อความสรุประบุช่วงเวลา จำนวนเหตุการณ์ ประเภทการโจมตี IP ต้นทางสูงสุด และช่วงรหัสเหตุการณ์ (อีเมลมีรายการล่าสุดไม่เกิน 20 รายการ) ช่วงที่ไม่มีเหตุการณ์จะไม่ส่ง
- การส่งทำในเธรดเบื้องหลังจึงไม่เพิ่มเวลาตอบสนองของการตรวจจับ ตัวนับและบัฟเฟอร์เก็บในหน่วยความจำ รีสตาร์ทแล้วเริ่มใหม่ และเหตุการณ์ที่ค้างในบัฟเฟอร์ตอนปิดเซิร์ฟเวอร์จะไม่ถูกส่ง
- ตั้ง `ALERT_DIGEST_SEC=0` เพื่อกลับไปส่งเหตุการณ์ High ทีละเหตุการณ์แบบเดิม (ใช้ cooldown ต่อประเภทการโจมตี)

## 6. REST API (ต้องเข้าสู่ระบบ)

| เส้นทาง | หน้าที่ |
|---|---|
| `POST /api/simulate_traffic` | เล่นซ้ำ 1 flow → ตรวจจับ → บันทึกเหตุการณ์ → แจ้งเตือน (ตอบ 503 ถ้าไม่มีโมเดลหรือข้อมูล Replay, 500 ถ้าทำนายล้มเหลว) |
| `GET /api/stats`, `GET /api/latency` | สถิติสะสมและเวลาประมวลผลจาก `latency_logs` |
| `GET /api/logs?page=&per_page=&from=&to=&type=&risk=&q=` | รายการเหตุการณ์แบบแบ่งหน้า/กรอง (ไม่ระบุ `page` = 50 รายการล่าสุดเป็น array) |
| `GET /api/incidents/<id>` | รายละเอียดเหตุการณ์และคำแนะนำรับมือ |
| `GET /api/incidents/export/csv` | ส่งออก CSV (รับตัวกรองชุดเดียวกับ `/api/logs`) |
| `GET /api/notifications?page=&per_page=&channel=` | ประวัติแจ้งเตือน (`channel` = `line` หรือ `email`) |
| `POST /api/notifications/resend/<id>` | ส่งซ้ำรายการที่ล้มเหลว (ข้ามขีดจำกัดความถี่) |
| `GET /api/system/info` | ข้อมูลจริงของระบบ: วันที่ฝึก, ผล Test, contamination, สถานะแจ้งเตือน (ไม่มีโทเคน) |
| `POST /api/incidents/purge` | ลบเหตุการณ์ที่เก่ากว่า 90 วัน |

ส่วนที่ไม่ต้องเข้าสู่ระบบ: `/login`, `/forgot-password`, `/reset-password/<token>`, `/verify-email-change/<token>` และลิงก์ยืนยันอีเมลของบัญชีใหม่

## 7. ความปลอดภัย

รหัสผ่านเก็บแบบแฮช · session cookie เป็น HttpOnly + SameSite=Lax (อายุ 8 ชั่วโมง) · คำขอ POST/PUT/DELETE ต้องมาจากเว็บเดียวกัน (ตรวจ Origin/Referer) · จำกัดการเดารหัสผ่าน (ผิดเกิน 5 ครั้งต่อ IP+อีเมล หรือ 30 ครั้งต่อ IP ภายใน 10 นาที ถูกล็อก 10 นาที) · ลิงก์ยืนยัน/รีเซ็ตเก็บเฉพาะแฮชของโทเคน ใช้ได้ครั้งเดียวและมีวันหมดอายุ · เปลี่ยนรหัสผ่านหรืออีเมลแล้ว session เดิมจะหมดอายุ

ข้อจำกัด: ผู้ใช้บทบาทเดียว (Administrator) · ไม่มี MFA และ audit log · ใช้เซิร์ฟเวอร์พัฒนาของ Flask และ HTTP · ตัวจำกัดการล็อกอินเก็บในหน่วยความจำ · ยังไม่ได้ทดสอบเจาะระบบโดยผู้เชี่ยวชาญ

## 8. การทำซ้ำผลการทดลอง

รันจากโฟลเดอร์หลักด้วย `python -m src.<ชื่อสคริปต์>` (ผลบันทึกใน `models\`)

| สคริปต์ | วัตถุประสงค์ | ไฟล์ผล |
|---|---|---|
| `ablation_study` | เปรียบเทียบ RF / IF / Hybrid (RF→IF) และแบบ IF→RF, เวลาต่อ flow | `ablation_results.csv`, `ablation_per_class.csv` |
| `leave_one_attack_out --rf multiclass` | **ผลหลัก (k = 40):** ประเมิน Unknown Attack แบบ Leave-One-Attack-Out ด้วย RF หลายคลาส + SMOTE ต่อคลาส (ตรงกับระบบที่ใช้งาน) และกวาดค่า contamination | `leave_one_attack_out_results_mc.csv`, `leave_one_attack_out_sweep_mc.csv` |
| `leave_one_attack_out --k N` | การวิเคราะห์ความไว: RF แบบสองคลาส (ไม่ระบุ `--rf`) ที่ k = 20 และ 40 | `leave_one_attack_out_results_k20.csv`, `leave_one_attack_out_results_k40.csv`, `leave_one_attack_out_sweep_k20.csv`, `leave_one_attack_out_sweep_k40.csv` |
| `leave_one_attack_out --k 20 --rf multiclass` | ผลเปรียบเทียบ: จำนวนคุณลักษณะ 20 ด้วย RF หลายคลาส (เทียบกับผลหลักที่ k = 40 ได้ตรง) | `leave_one_attack_out_results_k20_mc.csv`, `leave_one_attack_out_sweep_k20_mc.csv` |
| `select_k` | เลือกจำนวนคุณลักษณะ (20 / 40 / 76) จาก Validation set | `k_selection.json`, `k_selection_validation.csv`, `k_comparison_test.csv` |
| `compare_smote` | เปรียบเทียบผลเมื่อมี/ไม่มี SMOTE | `smote_comparison*.csv` |
| `feature_count_ablation [--ks 20,40,76]` | ผลเมื่อเปลี่ยนจำนวนคุณลักษณะ (ผลในรายงานใช้ `k_comparison_test*.csv` จาก `select_k`) | `feature_count_ablation*.csv` (ได้เมื่อรันสคริปต์ ไม่ได้เก็บใน repo) |
| `leakage_check`, `duplicate_conflict_check`, `feature_conflict_compare` | ตรวจแถวซ้ำ ป้ายขัดแย้ง และความมั่นใจ | `*.json` |
| `preprocessing_class_counts`, `port_dedup_effect` | จำนวนแถวต่อคลาสในแต่ละขั้นเตรียมข้อมูล, ผลของการตัดพอร์ตต่อการลบแถวซ้ำ | `*.csv` |
| `diagnose_if` | วินิจฉัย IF หลายรูปแบบ (ฝึกบน Train เลือกบน Validation) | `if_diagnosis*.csv` |
| `evaluate_metrics`, `plot_comparison` | กราฟ Confusion Matrix / ROC / PR และกราฟ LOAO | `plots\*.png` |
| `matched_fpr_loao [--seeds 42,1,2]` | เปรียบเทียบ RF ที่ลดเกณฑ์กับ Hybrid ที่งบ FPR เท่ากัน (LOAO, k = 20/40, หลาย seed, หยุดแล้วรันต่อได้) | `matched_fpr_loao_v2*.csv` |
| `benchmark_e2e --email <อีเมล> --n 2000` | วัดเวลาตอบสนอง end-to-end ผ่าน HTTP (ต้องเปิด `app.py` ไว้) | `e2e_benchmark_*.csv` |
| `benchmark_line --n 10` | วัดเวลาเรียก LINE push จริง (ส่งข้อความจริง นับเข้าโควตา) | `line_latency.csv` |

> **คำเตือน benchmark:** `benchmark_e2e` ทำให้ระบบเขียนข้อมูลลงฐานข้อมูลและอาจส่ง LINE/อีเมลจริงจำนวนมาก ควรรันเซิร์ฟเวอร์กับฐานข้อมูลแยก (`$env:NIDS_DB_PATH = "D:\hybrid-ids\nids_bench.db"`) และตั้ง `LINE_CHANNEL_ACCESS_TOKEN`, `LINE_USER_ID`, `EMAIL_TO` เป็นค่าว่างระหว่างวัด

### ชุดทดสอบอัตโนมัติ

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

ใช้โมเดลและฐานข้อมูลจำลองในโฟลเดอร์ชั่วคราว ไม่แตะ `nids.db` หรือ `models\` และไม่ส่ง LINE/อีเมลจริง

## 9. ผลหลัก (ณ การเทรนและการวัดครั้งล่าสุด)

ตัวเลขด้านล่างอ่านมาจากไฟล์ผลในโฟลเดอร์ `models\` หากฝึกโมเดลหรือรันการทดลองใหม่ ให้ใช้ค่าจากไฟล์ผลล่าสุดแทน

| รายการ | ผล | ที่มา |
|---|---|---|
| ข้อมูลหลังทำความสะอาด | 2,233,164 แถว (จาก 2,830,743) · Train/Val/Test = 1,339,898 / 446,633 / 446,633 | `preprocessing_class_counts.csv` |
| จำนวนคุณลักษณะ | k = 40 (ค่าน้อยที่สุดที่ F1 ของ RF บน Validation อยู่ภายใน 1 SE ของค่าที่ดีที่สุด) | `k_selection.json` |
| Test: Random Forest | Precision 0.9964 · Recall 0.9958 · FPR 0.0006 | `test_metrics.json` |
| Test: Hybrid (RF → IF) | Precision 0.9485 · Recall 0.9959 · FPR 0.0096 (IF เพิ่ม TP 1 แถว เพิ่ม FP 3,401 แถว) | `test_metrics.json`, `ablation_results.csv` |
| contamination ของ IF | 0.009 (เลือกจาก Validation ภายใต้งบ Hybrid FPR ≤ 1%) | `if_contamination.json` |
| Unknown Attack (LOAO, 14 คลาส, RF หลายคลาส, k = 40, contamination 0.009) | Detection Rate เฉลี่ย RF 0.3593 → Hybrid 0.4551 (Gain +0.0958) · Hybrid FPR เฉลี่ย 0.0098 · Gain ร้อยละ 97.3 มาจาก Heartbleed (+1.000) และ Infiltration (+0.3056) | `leave_one_attack_out_results_mc.csv` |
| Unknown Attack (การวิเคราะห์ความไว: RF สองคลาส, k=20) | RF 0.3587 → Hybrid 0.4588 (Gain +0.1001) · Hybrid FPR เฉลี่ย 0.0095 | `leave_one_attack_out_results_k20.csv` |
| Unknown Attack (ผลเปรียบเทียบ: RF หลายคลาส, k = 20, contamination 0.008) | Detection Rate เฉลี่ย RF 0.3386 → Hybrid 0.4406 (Gain +0.1020) · Hybrid FPR เฉลี่ย 0.0087 | `leave_one_attack_out_results_k20_mc.csv` |
| เวลาตอบสนอง (2,000 คำขอ, localhost, ปิด LINE และอีเมล) | ประมวลผลโมเดลเฉลี่ย 3.74 ms · E2E ฝั่งผู้เรียกเฉลี่ย 20.02 ms (p95 33.17, สูงสุด 50.58) | `e2e_benchmark_summary.csv` |
| เวลาเรียก LINE (n = 10) | เฉลี่ย 450.6 ms (สูงสุด 646.1) | `line_latency.csv` |

## 10. ข้อจำกัดสำคัญ

- ใช้ชุดข้อมูลเดียว (CICIDS2017) และแบ่งข้อมูลครั้งเดียว ไม่มี cross-validation
- ระบบเล่นซ้ำชุดทดสอบ ไม่ได้ดักจับแพ็กเก็ตจริง และการเล่นซ้ำขับด้วยเบราว์เซอร์ (ไม่เปิดหน้าเว็บ = ไม่มีการตรวจจับ)
- แถว Test ร้อยละ 0.17 มีเวกเตอร์คุณลักษณะ (40 ตัว) ซ้ำกับชุดฝึก และชุดฝึกมีป้ายขัดแย้งร้อยละ 0.02 ของแถว
- ค่าความมั่นใจของ RF ไม่ได้สอบเทียบ (ฝึกบนข้อมูลที่ผ่าน SMOTE) ไม่ควรตีความเป็นความน่าจะเป็นจริง
- ผล Unknown Attack ไวต่อคลาสที่มีตัวอย่างน้อยมาก (Heartbleed 11, Infiltration 36, SQL Injection 21 ตัวอย่าง) โดย Gain ของ IF ร้อยละ 97.3 มาจาก Heartbleed และ Infiltration สองคลาส; Hybrid ตรวจพบได้ตั้งแต่ร้อยละ 50 ขึ้นไปเพียง 6 จาก 14 คลาส และต่ำกว่าร้อยละ 10 ใน 4 คลาส (PortScan, Bot, FTP-Patator, SSH-Patator)
- ผลหลักของ LOAO ใช้ RF หลายคลาส + SMOTE ต่อคลาส ซึ่งตรงกับระบบที่ใช้งาน ผลเปรียบเทียบที่ k = 20 (`_k20_mc`) ใช้ RF แบบเดียวกันจึงเทียบได้ ส่วนผลจาก RF สองคลาส (`_k20`, `_k40`) เป็นการวิเคราะห์ความไว ไม่ควรนำไปเทียบตรงกับผลหลัก
- การทดสอบเวลาตอบสนองทำบนเครื่องเดียว ส่งทีละคำขอ ไม่ใช่การวัดปริมาณงานสูงสุด วัดในโหมดสรุปยอดโดยปิดการส่ง LINE และอีเมล และวัดก่อนแยกเส้นทางแจ้งเตือน LINE กับอีเมล ความหน่วงจากเกิดเหตุการณ์ถึงได้รับข้อความไม่ได้วัด
- การส่งซ้ำอัตโนมัติมีเฉพาะข้อความสรุปทาง LINE (ไม่เกิน 3 ครั้ง) อีเมลยังไม่มี และคิวอีเมลไม่จำกัดขนาด
- Unknown ระดับ Medium มาจาก IF ซึ่งเป็นแหล่งของการแจ้งเตือนผิดส่วนใหญ่ อีเมลสรุปแยกจึงอาจมีทราฟฟิกปกติปนอยู่มาก ควรใช้เป็นรายการให้ตรวจสอบ ไม่ใช่การยืนยันว่าถูกโจมตี

รายละเอียดเพิ่มเติมอยู่ในบทที่ 5 ของรายงาน

## 11. การแก้ปัญหาเบื้องต้น

| อาการ | วิธีแก้ |
|---|---|
| `ล็อกอินผิดหลายครั้งเกินไป` (429) | รอ 10 นาทีหรือรีสตาร์ท `app.py` |
| ล็อกอินไม่ได้ (401) | ตรวจบรรทัด `Database:` ใน banner ว่าเป็นไฟล์ที่ต้องการ (อาจมีตัวแปร `NIDS_DB_PATH` ค้างอยู่ในหน้าต่าง PowerShell) |
| ลืมรหัสผ่านและอีเมลรีเซ็ตใช้ไม่ได้ | หยุดเซิร์ฟเวอร์ แล้วรัน `python reset_admin.py` (พิมพ์รหัสแบบไม่แสดงบนจอ และ session เดิมจะใช้ไม่ได้) |
| หน้าฝึกโมเดลแสดง — | ไม่พบ `models\test_metrics.json` หรือ `models\leave_one_attack_out_results_mc.csv` ให้รัน `python main_train.py` / `python -m src.leave_one_attack_out --rf multiclass` |
| `/api/simulate_traffic` ตอบ 503 | ไม่พบโมเดล (`rf_model.pkl`, `if_model.pkl`) หรือ `test_split.pkl` ให้รัน `main_train.py` |
| กราฟหรือฟอนต์ไม่ขึ้นเมื่อออฟไลน์ | รัน `python vendor_assets.py` ขณะต่ออินเทอร์เน็ต |
| หน้าเว็บแสดงแบบเก่า | กด Ctrl+F5 |
| ข้อผิดพลาดตอนโหลดโมเดล (เวอร์ชัน scikit-learn) | ติดตั้งไลบรารีตาม `requirements.txt` หรือฝึกโมเดลใหม่ด้วย `python main_train.py` |
