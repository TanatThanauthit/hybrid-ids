"""
สร้างกราฟผลหลักของ Leave-One-Attack-Out (RF หลายคลาส ตรงกับระบบที่ใช้งาน)
  plots/comparison_rf_if_hybrid.png : RF / IF / Hybrid ที่ k = 20
  plots/comparison_k20_vs_k40.png   : Hybrid ที่ k = 20 เทียบ k = 40

วิธีรัน (จากโฟลเดอร์หลัก):  python -m src.plot_comparison
อ่านเฉพาะไฟล์ _mc.csv เท่านั้น ถ้าไม่พบจะหยุด ไม่ใช้ผล RF สองคลาสแทน
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import MODEL_DIR

PLOT_DIR = os.path.join(MODEL_DIR, "plots")
MAIN_CSV = "leave_one_attack_out_results_mc.csv"
K40_CSV = "leave_one_attack_out_results_k40_mc.csv"

plt.rcParams["font.sans-serif"] = ["Tahoma", "Leelawadee UI", "Loma", "Arial", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def load_results(filename):
    path = os.path.join(MODEL_DIR, filename)
    if not os.path.exists(path):
        raise SystemExit(f"❌ ไม่พบ {path} — รัน python -m src.leave_one_attack_out --rf multiclass "
                         "(เพิ่ม --k 40 สำหรับผล k = 40) ก่อน")
    return pd.read_csv(path).set_index("held_out_attack")


def draw(series, title, filename, label_last=True):
    """series: รายการของ (ชื่อ, ค่ารายคลาส, สี) ที่มี index ของคลาสเรียงเหมือนกัน"""
    names = series[0][1].index
    x = np.arange(len(names))
    width = 0.8 / len(series)
    fig, ax = plt.subplots(figsize=(14, 7))
    for i, (label, values, color) in enumerate(series):
        pos = x + (i - (len(series) - 1) / 2) * width
        ax.bar(pos, values, width, label=label, color=color)
        if label_last and i == len(series) - 1:
            for px, v in zip(pos, values):
                ax.text(px, v + 0.02, f"{v:.2f}", ha="center", va="bottom", fontsize=9, fontweight="bold", color=color)
    ax.set_ylabel("Detection Rate (Recall)", fontsize=12)
    ax.set_xlabel("Held-out Attack Type", fontsize=12)
    ax.set_title(title, fontsize=14, pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=45, ha="right")
    ax.legend(loc="upper left", fontsize=11)
    ax.grid(axis="y", linestyle="--", alpha=0.7)
    ax.set_axisbelow(True)
    ax.set_ylim(0, 1.1)
    fig.tight_layout()
    os.makedirs(PLOT_DIR, exist_ok=True)
    path = os.path.join(PLOT_DIR, filename)
    fig.savefig(path, dpi=300)
    plt.close(fig)
    print(f"✅ บันทึก {path}")


def main():
    k20 = load_results(MAIN_CSV).sort_values("Hybrid_DetectionRate")
    draw([("Random Forest (RF)", k20["RF_DetectionRate"], "#3498db"),
          ("Isolation Forest (IF)", k20["IF_DetectionRate"], "#e67e22"),
          ("Hybrid (RF → IF)", k20["Hybrid_DetectionRate"], "#c0392b")],
         "การตรวจจับ Unknown Attack แบบ Leave-One-Attack-Out (RF หลายคลาส, k = 20)", "comparison_rf_if_hybrid.png")
    k40 = load_results(K40_CSV).reindex(k20.index)
    draw([("Hybrid k = 20", k20["Hybrid_DetectionRate"], "#3498db"),
          ("Hybrid k = 40", k40["Hybrid_DetectionRate"], "#c0392b")],
         "Detection Rate ของ Hybrid: k = 20 เทียบ k = 40 (Leave-One-Attack-Out, RF หลายคลาส)",
         "comparison_k20_vs_k40.png")


if __name__ == "__main__":
    main()
