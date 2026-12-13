from config import SMOTE_TARGET_PER_CLASS


def apply_smote(X, y, target=None, random_state=42):
    """
    SMOTE แบบหลายคลาส (ใช้กับ Train set เท่านั้น — ห้ามใช้กับ Validation/Test)
    คลาสที่มีตัวอย่างน้อยกว่า `target` จะถูกเพิ่มด้วยข้อมูลสังเคราะห์จนครบ `target`
    คลาสที่มีตัวอย่างถึงเป้าหมายแล้ว (เช่น BENIGN) ไม่ถูกแตะต้อง
    คลาสที่มีน้อยกว่า 2 ตัวอย่างจะถูกข้าม (SMOTE ใช้ไม่ได้)
    """
    try:
        from imblearn.over_sampling import SMOTE
    except ImportError:
        raise ImportError("ไม่พบ imbalanced-learn — ติดตั้งด้วย: python -m pip install imbalanced-learn")

    target = target or SMOTE_TARGET_PER_CLASS
    counts = y.value_counts()
    strategy, skipped = {}, []
    for cls, n in counts.items():
        if n >= target:
            continue
        if n < 2:
            skipped.append((cls, int(n)))
        else:
            strategy[cls] = target
    for cls, n in skipped:
        print(f"  ⚠️ ข้าม SMOTE คลาส '{cls}' (มีเพียง {n} ตัวอย่าง)")
    if not strategy:
        print("  ไม่มีคลาสที่ต้องเพิ่มข้อมูล")
        return X, y

    # k_neighbors ต้องน้อยกว่าจำนวนตัวอย่างของคลาสที่เล็กที่สุดที่จะถูกเพิ่ม
    k = max(1, min(5, int(min(counts[c] for c in strategy)) - 1))
    X_res, y_res = SMOTE(sampling_strategy=strategy, k_neighbors=k, random_state=random_state).fit_resample(X, y)

    print(f"  SMOTE (k_neighbors={k}, เป้าหมาย {target:,}/คลาส): Train {len(X):,} -> {len(X_res):,} แถว")
    after = y_res.value_counts()
    for cls in sorted(strategy, key=lambda c: counts[c]):
        print(f"    {cls:<28} {int(counts[cls]):>7,} -> {int(after[cls]):>7,}")
    return X_res, y_res
