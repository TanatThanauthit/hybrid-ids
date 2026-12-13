# Hybrid Network Intrusion Detection System (Hybrid NIDS)

**A Hybrid Intrusion Detection System using Random Forest and Isolation Forest**

ระบบตรวจจับการบุกรุกเครือข่ายแบบผสมผสาน โดยใช้ Supervised Learning และ Unsupervised Anomaly Detection เพื่อตรวจจับทั้งการโจมตีที่รู้จัก (Known Attacks) และความผิดปกติที่ไม่เคยพบมาก่อน (Unknown Attacks)

---

## Project Overview

Hybrid NIDS เป็นระบบต้นแบบสำหรับตรวจจับภัยคุกคามทางเครือข่าย โดยใช้โมเดล Machine Learning สองรูปแบบร่วมกันในสถาปัตยกรรมแบบ Cascade:

- **Random Forest (RF):** จำแนกทราฟฟิกที่รู้จักและตรวจจับ Known Attacks แบบ Multi-class Classification
- **Isolation Forest (IF):** ตรวจสอบทราฟฟิกที่ RF จำแนกว่าเป็น Normal เพื่อค้นหาความผิดปกติหรือ Unknown Attacks

ระบบประกอบด้วย Flask Web Dashboard สำหรับแสดงผลการตรวจจับ บันทึกเหตุการณ์ ประเมินระดับความเสี่ยง และแจ้งเตือนผู้ดูแลระบบ

### Key Features

- Hybrid Detection Architecture (RF → IF)
- Known Attack and Unknown Anomaly Detection
- Risk Assessment: Low / Medium / High
- Real-time-style Traffic Replay Dashboard
- Incident Logging with SQLite
- LINE and Email Notifications
- Model Evaluation and Performance Benchmarking
- Leave-One-Attack-Out (LOAO) Evaluation

> **Research Prototype Disclaimer:** ระบบนี้ใช้การเล่นซ้ำ (Traffic Replay) จากชุดข้อมูล CICIDS2017 Test Set ที่เตรียมไว้แล้ว ไม่ใช่ระบบ Packet Capture จากเครือข่ายจริง ข้อมูล IP Address, Port และ Protocol ที่แสดงบนหน้าเว็บเป็นข้อมูลจำลอง และระบบไม่มีการบล็อก IP โดยอัตโนมัติ

---

## System Architecture

### Hybrid Detection Workflow

```mermaid
flowchart TD
    A["CICIDS2017 Test Set"] --> B["Traffic Replay"]
    B --> C["Random Forest Classifier"]
    C --> D{"P(Attack) > 0.5?"}
    D -->|Yes| E["Known Attack"]
    D -->|No| F["Isolation Forest"]
    F --> G{"Anomaly Detected?"}
    G -->|Yes| H["Unknown Anomaly"]
    G -->|No| I["Normal Traffic"]
    E --> J["Risk Assessment"]
    H --> J
    I --> J
    J --> K["SQLite Database"]
    K --> L["Flask Web Dashboard"]
    K --> M["LINE / Email Alert"]
```

### Detection Strategy

1. ทุก Flow จะถูกส่งผ่าน Random Forest ก่อน
2. หาก RF ตรวจพบการโจมตี จะจำแนกประเภทเป็น Known Attack
3. หาก RF จำแนกว่าเป็น Normal จะส่งต่อให้ Isolation Forest ตรวจสอบ
4. IF จะตรวจจับความผิดปกติที่อาจเป็น Unknown Attack
5. ผลลัพธ์จะถูกประเมินระดับความเสี่ยง บันทึกลง SQLite และแสดงบน Dashboard

### Risk Assessment

| Risk Level | Score | Description |
|---|---:|---|
| Low | 10 | Normal Traffic |
| Medium | 60 | Known Attack บางประเภท หรือ Unknown Anomaly ที่มีคะแนนต่ำกว่าเกณฑ์ High |
| High | 90 | การโจมตีที่มีความรุนแรง หรือ Unknown Anomaly ที่ผ่านเกณฑ์ |

---

## Data Flow Diagram (DFD)

### Level 0 – Context Diagram

```mermaid
flowchart LR
    U["Administrator"]
    D["CICIDS2017 Test Data"]
    S(("Hybrid NIDS"))
    DB[("SQLite Database")]
    N["LINE / Email"]

    U -->|"Login / Monitor / Configure"| S
    D -->|"Traffic Flow"| S
    S -->|"Dashboard / Detection Results"| U
    S <-->|"Incident / Logs / Model Records"| DB
    S -->|"High Risk Notifications"| N
```

### Level 1 – System Process

```mermaid
flowchart TD
    A["1. Traffic Replay"]
    B["2. Data Preprocessing"]
    C["3. Random Forest Detection"]
    D["4. Isolation Forest Detection"]
    E["5. Risk Assessment"]
    F[("D1: Incident Logs")]
    G[("D2: Notification Logs")]
    H["6. Web Dashboard"]
    I["7. Alert Notification"]

    A --> B --> C
    C -->|"Known Attack"| E
    C -->|"Normal Candidate"| D
    D -->|"Unknown Anomaly / Normal"| E
    E --> F
    F --> H
    F -->|"High Risk"| G
    G --> I
```

---

## Dataset

**CICIDS2017 – Canadian Institute for Cybersecurity Intrusion Detection Dataset**

ชุดข้อมูลใช้สำหรับการฝึกและประเมินโมเดลตรวจจับการบุกรุกเครือข่าย ประกอบด้วยทราฟฟิกปกติและการโจมตีหลายประเภท

ตัวอย่างกลุ่มการโจมตี:

- DDoS
- DoS
- PortScan
- Bot
- FTP-Patator
- SSH-Patator
- Web Attack
- Heartbleed
- Infiltration

หลังการทำความสะอาดข้อมูล มีข้อมูลทั้งหมด **2,233,164 records** จากข้อมูลเริ่มต้น 2,830,743 records

### Data Preparation

- Remove duplicate records
- Handle missing and infinite values
- Remove leakage-prone features
- Stratified Train / Validation / Test Split
- Feature Selection (Top 20 Features)
- Apply SMOTE to Training Data Only

| Dataset Split | Records |
|---|---:|
| Training | 1,339,898 |
| Validation | 446,633 |
| Testing | 446,633 |

---

## Machine Learning Models

### 1. Random Forest

ใช้สำหรับ Multi-class Classification เพื่อจำแนกประเภททราฟฟิกที่รู้จัก โดยเรียนรู้จากข้อมูลที่ผ่านการเตรียมและปรับสมดุลแล้ว

### 2. Isolation Forest

ใช้สำหรับ Unsupervised Anomaly Detection โดยฝึกจาก Normal Traffic เท่านั้น และเลือกค่า contamination จาก Validation Set ภายใต้งบประมาณ False Positive Rate ของ Hybrid ไม่เกิน 1%

ค่าที่เลือกจากการทดลองล่าสุด:

`contamination = 0.008`

### 3. Hybrid Model

นำ RF และ IF มาทำงานร่วมกันแบบ Cascade โดยใช้ RF เป็นตัวตรวจจับหลัก และใช้ IF ตรวจสอบเพิ่มเติมเมื่อ RF ตัดสินว่าเป็น Normal

---

## Experimental Results

ผลการทดลองจากไฟล์ผลลัพธ์ที่บันทึกไว้ใน Repository

### Classification Performance

| Metric | Random Forest | Hybrid |
|---|---:|---:|
| Precision | 0.9928 | 0.9493 |
| Recall | 0.9919 | 0.9919 |
| False Positive Rate | 0.0013 | 0.0094 |

ผลการทดลองแสดงให้เห็นว่า Hybrid มี Recall เท่ากับ RF ใน Test Set แต่มี Precision ลดลงและ False Positive Rate เพิ่มขึ้น จึงต้องพิจารณาความสมดุลระหว่างการตรวจจับและ False Alarms ด้วย

### Unknown Attack Detection (LOAO)

การประเมินแบบ Leave-One-Attack-Out ใช้ RF Multi-class และประเมินการตรวจจับการโจมตีที่ถูกกันออกจากการฝึก

| Metric | RF | Hybrid |
|---|---:|---:|
| Mean Unknown Detection Rate | 0.3386 | 0.4406 |
| Mean Hybrid FPR | — | 0.0087 |

**Detection Rate Gain: +0.1020**

ผลนี้เป็นค่าเฉลี่ยจากการทดลอง 14 Attack Classes โดยประสิทธิภาพแตกต่างกันในแต่ละประเภทการโจมตี และผลที่ดีขึ้นส่วนใหญ่มาจาก Heartbleed และ Infiltration

### Performance Benchmark

| Benchmark | Result |
|---|---:|
| Average Model Processing Time | 3.76 ms |
| Average End-to-End Latency | 25.52 ms |
| End-to-End p95 Latency | 34.64 ms |
| Maximum End-to-End Latency | 71.70 ms |
| Average LINE Notification Time | 450.6 ms |

> Latency results were measured on localhost with sequential requests. They should not be interpreted as maximum system throughput or production-scale performance.

### Evaluation Visualizations

**Model Comparison**

![Model Comparison](models/plots/comparison_rf_if_hybrid.png)

**Confusion Matrix**

![Confusion Matrix](models/plots/confusion_matrix.png)

**ROC Curve**

![ROC Curve](models/plots/roc_curve.png)

**Precision-Recall Curve**

![Precision Recall Curve](models/plots/pr_curve.png)

**Feature / Model Comparison (K=20 vs K=40)**

![K20 vs K40](models/plots/comparison_k20_vs_k40.png)

---

## Web Dashboard

ระบบพัฒนาด้วย Flask และใช้ SQLite สำหรับจัดเก็บข้อมูล

คุณสมบัติหลัก:

| Module | Description |
|---|---|
| Dashboard | แสดงภาพรวมและสถิติการตรวจจับ |
| Live Monitoring | แสดงผล Traffic Replay และ Detection Results |
| Incident Management | ค้นหา กรอง และดูรายละเอียดเหตุการณ์ |
| Notifications | ตรวจสอบสถานะการแจ้งเตือน LINE / Email |
| Model Training | แสดงผลการประเมินโมเดล |
| Settings | ตั้งค่าระบบและการแจ้งเตือน |
| Profile | จัดการข้อมูลบัญชีผู้ดูแลระบบ |

---

## Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python |
| Web Framework | Flask |
| Machine Learning | Scikit-learn |
| Data Processing | Pandas, NumPy |
| Imbalanced Learning | Imbalanced-learn (SMOTE) |
| Database | SQLite |
| Visualization | Chart.js, Matplotlib, Seaborn |
| Notification | LINE Messaging API, SMTP Email |
| Frontend | HTML, CSS, JavaScript, Jinja2 |

---

## Project Structure

```text
hybrid-ids/
│
├── app.py
├── config.py
├── hybrid_engine.py
├── main_train.py
├── requirements.txt
│
├── app/
│   ├── __init__.py
│   └── dashboard.py
│
├── src/
│   ├── preprocessing.py
│   ├── feature_selection.py
│   ├── train_rf.py
│   ├── train_if.py
│   ├── evaluation.py
│   ├── leave_one_attack_out.py
│   └── ...
│
├── models/
│   ├── plots/
│   ├── test_metrics.json
│   ├── ablation_results.csv
│   ├── leave_one_attack_out_results_mc.csv
│   └── ...
│
├── templates/
├── static/
├── requirements.txt
└── README.md
```

หมายเหตุ: ไฟล์ Dataset, Database, Environment Secrets และ Trained Model Artifacts ไม่ได้รวมอยู่ใน Repository

---

## Installation and Setup

### Requirements

- Windows / Linux
- Python 3.x compatible with the pinned dependencies
- pip

### 1. Clone Repository

```bash
git clone https://github.com/TanatThanauthit/hybrid-ids.git
cd hybrid-ids
```

### 2. Create Virtual Environment

Windows PowerShell:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure Environment Variables

สร้างไฟล์ `.env` ในโฟลเดอร์หลัก และกำหนดค่าที่จำเป็น

```env
FLASK_SECRET_KEY=replace_with_a_secure_random_secret
NIDS_ADMIN_PASSWORD=replace_with_a_strong_password

LINE_CHANNEL_ACCESS_TOKEN=
LINE_USER_ID=

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_SSL=0
SMTP_USER=
SMTP_PASSWORD=
EMAIL_FROM=
EMAIL_TO=
```

สร้าง Secret Key ด้วยคำสั่ง:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

นำค่าที่ได้ไปใส่ใน `FLASK_SECRET_KEY` ห้ามเผยแพร่ไฟล์ `.env` หรือ Token จริงบน GitHub

### 5. Prepare Model Artifacts

หากต้องการฝึกโมเดลใหม่ ต้องเตรียมไฟล์ CICIDS2017 CSV ไว้ในโฟลเดอร์ `data/` ก่อน

จากนั้นรัน:

```powershell
python main_train.py
```

ระบบจะสร้าง Model Artifacts และไฟล์ผลการประเมินไว้ใน `models/`

### 6. Run Web Application

```powershell
python app.py
```

เปิดเว็บเบราว์เซอร์ที่:

```text
http://127.0.0.1:5000
```

ระบบจะสร้างบัญชี Administrator เริ่มต้นตามการตั้งค่าใน `.env` หรือสร้างรหัสผ่านสุ่มและแสดงใน Terminal เมื่อยังไม่มีบัญชีผู้ดูแลระบบ

---

## Research Reproducibility

สคริปต์สำหรับทำซ้ำการทดลอง:

| Script | Purpose |
|---|---|
| `main_train.py` | Train final RF and IF models |
| `src/leave_one_attack_out.py` | Leave-One-Attack-Out evaluation |
| `src/ablation_study.py` | Compare RF, IF and Hybrid |
| `src/compare_smote.py` | SMOTE comparison |
| `src/feature_count_ablation.py` | Feature count analysis |
| `src/evaluate_metrics.py` | Model evaluation |
| `src/plot_comparison.py` | Generate evaluation plots |
| `src/benchmark_e2e.py` | End-to-end latency benchmark |
| `src/benchmark_line.py` | LINE notification latency |

รันการทดลองจาก Root Directory ด้วยรูปแบบ:

```powershell
python -m src.leave_one_attack_out --rf multiclass
```

โปรดตรวจสอบพารามิเตอร์และคำอธิบายในแต่ละสคริปต์ก่อนรันการทดลอง

---

## Limitations

- ระบบใช้ CICIDS2017 Dataset เพียงชุดเดียว
- ระบบทำ Traffic Replay จาก Test Set ไม่ได้จับแพ็กเก็ตจาก Network Interface จริง
- ยังไม่มี Cross-validation
- RF Confidence ยังไม่ได้ผ่าน Probability Calibration
- ประสิทธิภาพการตรวจจับ Unknown Attacks แตกต่างกันตามประเภทและจำนวนตัวอย่างของแต่ละคลาส
- ผล Latency เป็นการทดสอบบน localhost แบบ Sequential Requests
- ระบบเป็น Research Prototype ไม่ใช่ Production-grade NIDS
- ยังไม่มี Automatic IP Blocking

การนำไปใช้งานจริงควรผ่านการทดสอบด้านความปลอดภัย ประสิทธิภาพ และความน่าเชื่อถือเพิ่มเติม

---

## Security Notes

- ห้าม Commit `.env`, Database, Passwords หรือ API Tokens
- ใช้ Secret Key ที่มีความปลอดภัย
- เปลี่ยนรหัสผ่าน Administrator เริ่มต้น
- ตรวจสอบการตั้งค่า LINE และ SMTP ก่อนเปิดใช้งานการแจ้งเตือน
- ควรแยก Database สำหรับการทดสอบ Benchmark ออกจาก Database ที่ใช้งานจริง

---

## Authors

**ธนัช ทานอุทิศ · อังคณา กันจินะ**

Information Technology Program  
University of Phayao

---

## License

No license has been specified yet. All rights are reserved by the authors unless a license is added to this repository.
