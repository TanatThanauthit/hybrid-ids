"""
extra_metrics.py — ตัวชี้วัดเพิ่มเติมตามขอบเขตงานวิจัย (บทที่ 1 ข้อ 4.4-4.6)
คำนวณบน Test set ชุดเดียวกับ main_train.py / ablation_study.py (models/test_split.pkl)
  - ROC-AUC และ PR-AUC (Attack เป็นคลาสบวก) ของ RF และ IF
  - Macro / Weighted F1-score ของ RF แบบหลายคลาส + F1 รายคลาส
  - Confusion Matrix แบบหลายคลาส (CSV + รูป)
  - กราฟ ROC / PR พร้อมจุดทำงานของ Hybrid (RF -> IF) (ป้ายในกราฟเป็นภาษาอังกฤษ เพราะฟอนต์เริ่มต้นของ matplotlib ไม่รองรับภาษาไทย)
ไม่แก้ไขโมเดลหรือไฟล์ผลเดิม บันทึกไฟล์ใหม่ลงโฟลเดอร์ models เท่านั้น
วิธีรัน (จาก D:\\hybrid-ids):  python extra_metrics.py
"""
import os
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    roc_auc_score, average_precision_score, roc_curve, precision_recall_curve,
    f1_score, classification_report, confusion_matrix,
)
from src.rf_decision import rf_decide, BENIGN_LABEL
from src.evaluation import predict_systems
from config import MODEL_DIR


def main():
    path = os.path.join(MODEL_DIR, "test_split.pkl")
    if not os.path.exists(path):
        raise SystemExit(f"❌ ไม่พบ {path} — กรุณารัน main_train.py ก่อน")
    d = joblib.load(path)
    rf = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    iforest = joblib.load(os.path.join(MODEL_DIR, "if_model.pkl"))
    features = list(rf.feature_names_in_)
    X = d["X"][features]
    y_bin = np.asarray(d["y_bin"]).astype(int)
    y_multi = np.asarray(d["y_multi"])
    print(f"Test: {len(X):,} flows (Attack {int(y_bin.sum()):,} / Normal {int((y_bin == 0).sum()):,})")

    # ---- คะแนนต่อเนื่องของแต่ละโมเดล (ค่ายิ่งสูง ยิ่งน่าจะเป็น Attack) ----
    rf_flag, rf_type, rf_score = rf_decide(rf, X)           # rf_score = ความน่าจะเป็นรวมของคลาสโจมตี
    rf_score = np.asarray(rf_score, dtype=float)
    if_score = -iforest.score_samples(X)                    # ยิ่งสูงยิ่งผิดปกติ
    _, _, _, hybrid_pred = predict_systems(rf, iforest, X)  # Cascade RF -> IF (ผลตัดสินแบบเดียวกับระบบจริง)
    hybrid_pred = np.asarray(hybrid_pred).astype(int)

    out = {}
    # ---- 1) ROC-AUC / PR-AUC (Attack เป็นคลาสบวก) ----
    for name, score in [("Random Forest", rf_score), ("Isolation Forest", if_score)]:
        out[name] = {
            "ROC_AUC": float(roc_auc_score(y_bin, score)),
            "PR_AUC": float(average_precision_score(y_bin, score)),
        }
    tp = int(((hybrid_pred == 1) & (y_bin == 1)).sum()); fn = int(((hybrid_pred == 0) & (y_bin == 1)).sum())
    fp = int(((hybrid_pred == 1) & (y_bin == 0)).sum()); tn = int(((hybrid_pred == 0) & (y_bin == 0)).sum())
    hyb_tpr, hyb_fpr, hyb_prec = tp / (tp + fn), fp / (fp + tn), tp / (tp + fp)
    out["Hybrid (RF -> IF)"] = {
        "ROC_AUC": None, "PR_AUC": None,
        "note": "ระบบ Hybrid ตัดสินแบบ 0/1 ไม่มีคะแนนต่อเนื่อง จึงรายงานจุดทำงานแทน AUC",
        "operating_point": {"TPR_Recall": hyb_tpr, "FPR": hyb_fpr, "Precision": hyb_prec},
    }

    # ---- 2) Macro / Weighted F1 ของ RF แบบหลายคลาส (ใช้กฎตัดสินเดียวกับระบบ) ----
    y_pred_multi = np.where(np.asarray(rf_flag).astype(int) == 1, np.asarray(rf_type), BENIGN_LABEL)
    labels = sorted(set(y_multi) | set(y_pred_multi))
    out["RF_multiclass"] = {
        "Macro_F1": float(f1_score(y_multi, y_pred_multi, labels=labels, average="macro", zero_division=0)),
        "Weighted_F1": float(f1_score(y_multi, y_pred_multi, labels=labels, average="weighted", zero_division=0)),
        "n_classes": len(labels),
    }
    rep = pd.DataFrame(classification_report(y_multi, y_pred_multi, labels=labels, output_dict=True, zero_division=0)).T
    rep.index.name = "Class"
    rep.to_csv(os.path.join(MODEL_DIR, "multiclass_report.csv"), encoding="utf-8-sig")

    # ---- 3) Confusion Matrix แบบหลายคลาส ----
    cm = confusion_matrix(y_multi, y_pred_multi, labels=labels)
    pd.DataFrame(cm, index=[f"จริง: {l}" for l in labels], columns=[f"ทาย: {l}" for l in labels]).to_csv(
        os.path.join(MODEL_DIR, "confusion_matrix_multiclass.csv"), encoding="utf-8-sig")

    with open(os.path.join(MODEL_DIR, "extra_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    # ---- แสดงผล ----
    print("\n=== ROC-AUC / PR-AUC (Attack = คลาสบวก) ===")
    for k in ["Random Forest", "Isolation Forest"]:
        print(f"{k:<18} ROC-AUC={out[k]['ROC_AUC']:.4f}  PR-AUC={out[k]['PR_AUC']:.4f}")
    op = out["Hybrid (RF -> IF)"]["operating_point"]
    print(f"{'Hybrid (RF -> IF)':<18} จุดทำงาน Recall={op['TPR_Recall']:.4f}  FPR={op['FPR']:.4f}  Precision={op['Precision']:.4f}")
    print(f"\n=== RF หลายคลาส ({len(labels)} คลาส) ===")
    print(f"Macro F1={out['RF_multiclass']['Macro_F1']:.4f}  Weighted F1={out['RF_multiclass']['Weighted_F1']:.4f}")
    print(rep.round(4).to_string())

    # ---- กราฟ (ต้องมี matplotlib) ----
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(5.5, 5))
        for name, score in [("Random Forest", rf_score), ("Isolation Forest", if_score)]:
            fpr, tpr, _ = roc_curve(y_bin, score)
            ax.plot(fpr, tpr, label=f"{name} (AUC = {out[name]['ROC_AUC']:.4f})")
        ax.scatter([hyb_fpr], [hyb_tpr], color="red", zorder=5, label="Hybrid (RF -> IF) operating point")
        ax.plot([0, 1], [0, 1], "k--", lw=0.8)
        ax.set_xlabel("False Positive Rate"); ax.set_ylabel("True Positive Rate (Recall)")
        ax.set_title("ROC Curve (Test set)"); ax.legend(loc="lower right"); fig.tight_layout()
        fig.savefig(os.path.join(MODEL_DIR, "roc_curve.png"), dpi=200); plt.close(fig)

        fig, ax = plt.subplots(figsize=(5.5, 5))
        for name, score in [("Random Forest", rf_score), ("Isolation Forest", if_score)]:
            p, r, _ = precision_recall_curve(y_bin, score)
            ax.plot(r, p, label=f"{name} (PR-AUC = {out[name]['PR_AUC']:.4f})")
        ax.scatter([hyb_tpr], [hyb_prec], color="red", zorder=5, label="Hybrid (RF -> IF) operating point")
        ax.set_xlabel("Recall"); ax.set_ylabel("Precision")
        ax.set_title("Precision-Recall Curve (Test set)"); ax.legend(loc="lower left"); fig.tight_layout()
        fig.savefig(os.path.join(MODEL_DIR, "pr_curve.png"), dpi=200); plt.close(fig)

        cmn = cm / cm.sum(axis=1, keepdims=True).clip(min=1)
        fig, ax = plt.subplots(figsize=(9, 8))
        im = ax.imshow(cmn, cmap="Blues", vmin=0, vmax=1)
        ax.set_xticks(range(len(labels))); ax.set_yticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=60, ha="right", fontsize=8); ax.set_yticklabels(labels, fontsize=8)
        for i in range(len(labels)):
            for j in range(len(labels)):
                if cm[i, j]:
                    ax.text(j, i, f"{cm[i, j]:,}", ha="center", va="center", fontsize=6,
                            color="white" if cmn[i, j] > 0.5 else "black")
        ax.set_xlabel("Predicted"); ax.set_ylabel("True"); ax.set_title("RF multi-class confusion matrix (color = row proportion)")
        fig.colorbar(im, fraction=0.046); fig.tight_layout()
        fig.savefig(os.path.join(MODEL_DIR, "confusion_matrix_multiclass.png"), dpi=200); plt.close(fig)
        print("\n✅ บันทึกกราฟ roc_curve.png, pr_curve.png, confusion_matrix_multiclass.png")
    except ImportError:
        print("\n⚠️ ไม่พบ matplotlib จึงข้ามการวาดกราฟ (pip install matplotlib) ตัวเลขและไฟล์ CSV บันทึกแล้ว")

    print(f"✅ บันทึก extra_metrics.json, multiclass_report.csv, confusion_matrix_multiclass.csv ที่ {MODEL_DIR}")


if __name__ == "__main__":
    main()
