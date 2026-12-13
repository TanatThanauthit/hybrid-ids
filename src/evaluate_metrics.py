import os
import joblib
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.metrics import (
    confusion_matrix, 
    roc_curve, auc, 
    precision_recall_curve, 
    classification_report,
    average_precision_score
)
from src.rf_decision import rf_decide
from config import MODEL_DIR

# ตั้งค่าโฟลเดอร์สำหรับเซฟรูป
PLOT_DIR = os.path.join(MODEL_DIR, "plots")
os.makedirs(PLOT_DIR, exist_ok=True)

# ตั้งค่าฟอนต์ให้รองรับภาษาไทย (ถ้าเครื่องมีฟอนต์)
plt.rcParams['font.sans-serif'] = ['Tahoma', 'Leelawadee UI', 'Arial']
plt.rcParams['axes.unicode_minus'] = False

def load_data_for_eval():
    print("⏳ กำลังโหลด Test set ที่ main_train.py บันทึกไว้ (ข้อมูลที่โมเดลไม่เคยเห็น)...")
    path = os.path.join(MODEL_DIR, "test_split.pkl")
    if not os.path.exists(path):
        print(f"❌ ไม่พบ {path} — กรุณารัน main_train.py ก่อน")
        exit(1)
    d = joblib.load(path)
    print(f"   Test: {len(d['X']):,} flows")
    return d["X"], d["y_bin"].values

def run_evaluation():
    X, y_true = load_data_for_eval()
    
    print("⏳ กำลังโหลดโมเดล Random Forest...")
    rf_model = joblib.load(os.path.join(MODEL_DIR, "rf_model.pkl"))
    
    print("⏳ กำลังทำนายผล...")
    # RF เป็น multi-class: แปลงเป็น Normal/Attack และใช้ P(Attack) = 1 - P(BENIGN)
    y_pred, _, y_proba = rf_decide(rf_model, X)
    
    # 1. แสดง Classification Report บน Terminal
    print("\n" + "="*50)
    print("Classification Report (Random Forest)")
    print("="*50)
    print(classification_report(y_true, y_pred, target_names=["Normal", "Attack"]))
    
    # 2. วาด Confusion Matrix
    print("🎨 กำลังวาด Confusion Matrix...")
    cm = confusion_matrix(y_true, y_pred)
    plt.figure(figsize=(6, 5))
    sns.heatmap(cm, annot=True, fmt='d', cmap='Blues', 
                xticklabels=['Normal', 'Attack'], 
                yticklabels=['Normal', 'Attack'])
    plt.title('Confusion Matrix - Random Forest', fontsize=14)
    plt.ylabel('True Label', fontsize=12)
    plt.xlabel('Predicted Label', fontsize=12)
    plt.tight_layout()
    plt.savefig(os.path.join(PLOT_DIR, "confusion_matrix.png"), dpi=300)
    plt.close()
    
    # 3. วาด ROC Curve
    print("🎨 กำลังวาด ROC Curve...")
    fpr, tpr, _ = roc_curve(y_true, y_proba)
    roc_auc = auc(fpr, tpr)
    
    plt.figure(figsize=(6, 5))
    plt.plot(fpr, tpr, color='darkorange', lw=2, label=f'ROC curve (AUC = {roc_auc:.4f})')
    plt.plot([0, 1], [0, 1], color='navy', lw=2, linestyle='--')
    plt.xlim([0.0, 1.0])
    plt.ylim([0.0, 1.05])
    plt.xlabel('False Positive Rate', fontsize=12)
    plt.ylabel('True Positive Rate', fontsize=12)
    plt.title('ROC Curve - Random Forest', fontsize=14)
    plt.legend(loc="lower right")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(PLOT_DIR, "roc_curve.png"), dpi=300)
    plt.close()
    
    # 4. วาด PR Curve (Precision-Recall)
    print("🎨 กำลังวาด Precision-Recall Curve...")
    precision, recall, _ = precision_recall_curve(y_true, y_proba)
    avg_precision = average_precision_score(y_true, y_proba)
    
    plt.figure(figsize=(6, 5))
    plt.plot(recall, precision, color='green', lw=2, label=f'PR curve (AP = {avg_precision:.4f})')
    plt.xlabel('Recall', fontsize=12)
    plt.ylabel('Precision', fontsize=12)
    plt.title('Precision-Recall Curve - Random Forest', fontsize=14)
    plt.legend(loc="lower left")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(PLOT_DIR, "pr_curve.png"), dpi=300)
    plt.close()

    print("\n" + "="*50)
    print(f"✅ สร้างกราฟเสร็จสมบูรณ์! บันทึกไว้ที่โฟลเดอร์: {PLOT_DIR}")
    print("="*50)

if __name__ == "__main__":
    # ตรวจสอบว่ามี matplotlib และ seaborn หรือยัง
    try:
        import matplotlib.pyplot as plt
        import seaborn as sns
    except ImportError:
        print("❌ กรุณาติดตั้งไลบรารีก่อน: pip install matplotlib seaborn")
        exit(1)
        
    run_evaluation()