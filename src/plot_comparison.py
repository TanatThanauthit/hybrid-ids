import os
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
from config import MODEL_DIR

# ตั้งค่าโฟลเดอร์สำหรับเซฟรูป
PLOT_DIR = os.path.join(MODEL_DIR, "plots")
os.makedirs(PLOT_DIR, exist_ok=True)

# ตั้งค่าฟอนต์
plt.rcParams['font.sans-serif'] = ['Tahoma', 'Leelawadee UI', 'Arial']
plt.rcParams['axes.unicode_minus'] = False

def plot_comparison():
    csv_path = os.path.join(MODEL_DIR, "leave_one_attack_out_results.csv")
    if not os.path.exists(csv_path):
        print("❌ ไม่พบไฟล์ผลลัพธ์ leave_one_attack_out_results.csv")
        return

    df = pd.read_csv(csv_path)
    
    # ล้างชื่อ Attack ที่มีปัญหาตัวอักษรเพี้ยน (Web Attack ï¿½)
    df['held_out_attack'] = df['held_out_attack'].str.replace('ï¿½', '–')
    
    # เรียงลำดับจากผล Hybrid น้อยไปมาก เพื่อให้กราฟดูง่าย
    df = df.sort_values(by='Hybrid_DetectionRate', ascending=True)

    # ตั้งค่าตำแหน่งแท่งกราฟ
    x = np.arange(len(df['held_out_attack']))
    width = 0.25

    fig, ax = plt.subplots(figsize=(14, 7))
    
    # วาดแท่งกราฟ 3 ชุด
    rects1 = ax.bar(x - width, df['RF_DetectionRate'], width, label='Random Forest (RF)', color='#3498db')
    rects2 = ax.bar(x, df['IF_DetectionRate'], width, label='Isolation Forest (IF)', color='#e67e22')
    rects3 = ax.bar(x + width, df['Hybrid_DetectionRate'], width, label='Hybrid (RF + IF)', color='#e74c3c')

    # ตั้งค่าหัวข้อและแกน
    ax.set_ylabel('Detection Rate (Recall)', fontsize=12)
    ax.set_xlabel('Held-out Attack Type', fontsize=12)
    ax.set_title('เปรียบเทียบประสิทธิภาพการตรวจจับ Unknown Attack (Leave-One-Attack-Out)', fontsize=14, pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(df['held_out_attack'], rotation=45, ha='right')
    ax.legend(loc='upper left', fontsize=11)
    
    # เพิ่มเส้นตารางแนวนอน
    ax.grid(axis='y', linestyle='--', alpha=0.7)
    ax.set_ylim(0, 1.1) # ให้กราฟสูงสุดที่ 1.0 (100%) เผื่อที่ให้ Label
    
    # แสดงตัวเลขบนแท่งกราฟ Hybrid เพื่อให้เห็นชัดๆ
    for i, v in enumerate(df['Hybrid_DetectionRate']):
        ax.text(i + width, v + 0.02, f'{v:.2f}', ha='center', va='bottom', fontsize=9, fontweight='bold', color='#c0392b')

    plt.tight_layout()
    
    # เซฟรูป
    save_path = os.path.join(PLOT_DIR, "comparison_rf_if_hybrid.png")
    plt.savefig(save_path, dpi=300)
    plt.close()
    
    print(f"✅ สร้างกราฟเปรียบเทียบเสร็จสมบูรณ์! บันทึกไว้ที่: {save_path}")

if __name__ == "__main__":
    plot_comparison()