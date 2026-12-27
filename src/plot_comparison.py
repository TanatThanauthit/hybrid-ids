"""
สร้างกราฟผลหลักของ Leave-One-Attack-Out (RF หลายคลาส ตรงกับระบบที่ใช้งาน)
  plots/comparison_rf_if_hybrid.png : RF / IF / Hybrid ที่ k ของการทดลองหลัก (config.TOP_K_FEATURES)
  plots/comparison_k20_vs_k<K>.png  : Hybrid ที่ k = 20 เทียบ k ของการทดลองหลัก (ถ้าการทดลองหลักเป็น 20 จะเทียบกับ 40)

วิธีรัน (จากโฟลเดอร์หลัก):  python -m src.plot_comparison
อ่านเฉพาะไฟล์ _mc.csv เท่านั้น ถ้าไม่พบจะหยุด ไม่ใช้ผล RF สองคลาสแทน
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import MODEL_DIR, TOP_K_FEATURES

PLOT_DIR = os.path.join(MODEL_DIR, "plots")
MAIN_CSV = "leave_one_attack_out_results_mc.csv"
COMPARE_K = 40 if TOP_K_FEATURES == 20 else 20
COMPARE_CSV = f"leave_one_attack_out_results_k{COMPARE_K}_mc.csv"

plt.rcParams["font.sans-serif"] = ["Tahoma", "Leelawadee UI", "Loma", "Arial", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def load_results(filename):
    path = os.path.join(MODEL_DIR, filename)
    if not os.path.exists(path):
        raise SystemExit(f"❌ ไม่พบ {path} — รัน python -m src.leave_one_attack_out --rf multiclass "
                         f"(เพิ่ม --k {COMPARE_K} สำหรับผล k = {COMPARE_K}) ก่อน")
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
    main_df = load_results(MAIN_CSV).sort_values("Hybrid_DetectionRate")
    draw([("Random Forest (RF)", main_df["RF_DetectionRate"], "#3498db"),
          ("Isolation Forest (IF)", main_df["IF_DetectionRate"], "#e67e22"),
          ("Hybrid (RF → IF)", main_df["Hybrid_DetectionRate"], "#c0392b")],
         f"การตรวจจับ Unknown Attack แบบ Leave-One-Attack-Out (RF หลายคลาส, k = {TOP_K_FEATURES})",
         "comparison_rf_if_hybrid.png")
    by_k = {TOP_K_FEATURES: main_df, COMPARE_K: load_results(COMPARE_CSV).reindex(main_df.index)}
    low, high = sorted(by_k)
    draw([(f"Hybrid k = {low}", by_k[low]["Hybrid_DetectionRate"], "#3498db"),
          (f"Hybrid k = {high}", by_k[high]["Hybrid_DetectionRate"], "#c0392b")],
         f"Detection Rate ของ Hybrid: k = {low} เทียบ k = {high} (Leave-One-Attack-Out, RF หลายคลาส)",
         f"comparison_k{low}_vs_k{high}.png")


if __name__ == "__main__":
    main()
