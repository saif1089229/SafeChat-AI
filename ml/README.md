# SafeChat AI — Offensive Language Model

This folder contains the training and evaluation pipeline for SafeChat AI's local offensive-language classifier.

## Dataset
- **Source**: OffensEval 2019 (OLID / TweetEval `offensive` benchmark, SemEval-2019 Task 6).
- **Splits**: 11,916 training rows, 1,324 validation rows, 860 test rows (`0 = not offensive`, `1 = offensive`).
- **Cleaning**: HTML entity unescaping, removal of `@mentions` and URLs, `#` stripping, whitespace normalization, lowercasing, and deduplication of the training split.

## Model
- **Features**: Combined TF-IDF (`FeatureUnion`) of word n-grams `(1, 2)` and character n-grams `(3, 5)` within word boundaries (`char_wb`) to catch both phrases and misspelled/obfuscated insults.
- **Classifier**: `LogisticRegression(class_weight='balanced')`, outputting a calibrated probability score in `[0, 1]`.
- **Policy Integration**: Loaded by `backend/safechat/moderation.py` from `backend/safechat/models/offensive_model.joblib` and evaluated against the `offensive language` thresholds in the `"Policies"` table (`warn: 0.50`, `block: 0.85`).

## Reproducing
```powershell
backend\.venv\Scripts\python.exe ml\download_dataset.py
backend\.venv\Scripts\python.exe ml\train_offensive_model.py
```

The training script writes:
- `backend/safechat/models/offensive_model.joblib` (model used by FastAPI)
- `ml/evaluation_report.json` (accuracy, precision, recall, F1, ROC-AUC, confusion matrix, and threshold sweep)
