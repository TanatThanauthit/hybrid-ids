import pandas as pd
from sklearn.ensemble import RandomForestClassifier
import joblib, os
from config import MODEL_DIR, TOP_K_FEATURES

def select_features_rf(X, y, top_k=TOP_K_FEATURES):
    rf = RandomForestClassifier(n_estimators=100, random_state=42, n_jobs=-1)
    rf.fit(X, y)
    imp = pd.Series(rf.feature_importances_, index=X.columns).sort_values(ascending=False)
    selected = imp.head(top_k).index.tolist()
    joblib.dump(selected, os.path.join(MODEL_DIR, "selected_features.pkl"))
    print(f"[Feature Selection] เลือก {len(selected)} ฟีเจอร์:")
    for f, v in imp.head(top_k).items():
        print(f"  {f}: {v:.4f}")
    return selected