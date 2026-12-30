"""Train and test our offensive language model on OffensEval 2019 (OLID).

Usage:
    python ml/download_dataset.py
    python ml/train_offensive_model.py
"""

import csv
import html
import json
import re
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import FeatureUnion, Pipeline

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'ml' / 'data'
MODEL_PATH = ROOT / 'backend' / 'safechat' / 'models' / 'offensive_model.joblib'
REPORT_PATH = ROOT / 'ml' / 'evaluation_report.json'
# The admin dashboard changes thresholds in steps of 0.05, so the same steps are compared here.
THRESHOLDS = [round(0.30 + 0.05 * step, 2) for step in range(14)]
MAX_BLOCK_FALSE_POSITIVE_RATE = 0.01

MENTION_RE = re.compile(r'@\w+')
URL_RE = re.compile(r'https?://\S+|www\.\S+', re.IGNORECASE)
SPACE_RE = re.compile(r'\s+')


def clean_text(text: str) -> str:
    text = html.unescape(text or '')
    text = MENTION_RE.sub(' ', text)
    text = URL_RE.sub(' ', text)
    text = text.replace('#', '')
    return SPACE_RE.sub(' ', text).strip().lower()


def load_split(name: str, deduplicate: bool = False) -> tuple[list[str], list[int]]:
    path = DATA_DIR / f'offenseval_{name}.csv'
    if not path.is_file():
        raise SystemExit(f'Missing {path}. Run `python ml/download_dataset.py` first.')
    texts, labels = [], []
    seen = set()
    with path.open('r', encoding='utf-8', newline='') as handle:
        for row in csv.DictReader(handle):
            cleaned = clean_text(row['text'])
            if not cleaned:
                continue
            if deduplicate and cleaned in seen:
                continue
            seen.add(cleaned)
            texts.append(cleaned)
            labels.append(int(row['label']))
    return texts, labels


def build_pipeline() -> Pipeline:
    features = FeatureUnion([
        ('word', TfidfVectorizer(
            ngram_range=(1, 2),
            min_df=2,
            max_features=30000,
            sublinear_tf=True,
        )),
        ('char', TfidfVectorizer(
            analyzer='char_wb',
            ngram_range=(3, 5),
            min_df=3,
            max_features=30000,
            sublinear_tf=True,
        )),
    ])
    classifier = LogisticRegression(
        max_iter=1000,
        class_weight='balanced',
        C=1.0,
        random_state=42,
    )
    return Pipeline([
        ('features', features),
        ('clf', classifier),
    ])


def evaluate_split(probs, y_true, threshold: float = 0.5) -> dict:
    preds = [1 if p >= threshold else 0 for p in probs]
    tn, fp, fn, tp = confusion_matrix(y_true, preds).ravel()
    return {
        'threshold': threshold,
        'accuracy': round(float(accuracy_score(y_true, preds)), 4),
        'precision_offensive': round(float(precision_score(y_true, preds, zero_division=0)), 4),
        'false_positive_rate': round(float(fp / (fp + tn)), 4),
        'recall_offensive': round(float(recall_score(y_true, preds, zero_division=0)), 4),
        'f1_offensive': round(float(f1_score(y_true, preds, zero_division=0)), 4),
        'f1_macro': round(float(f1_score(y_true, preds, average='macro', zero_division=0)), 4),
        'roc_auc': round(float(roc_auc_score(y_true, probs)), 4),
        'confusion_matrix': {'tn': int(tn), 'fp': int(fp), 'fn': int(fn), 'tp': int(tp)},
    }


def choose_thresholds(sweep):
    """Choose both thresholds from the validation split only.

    Warn: the best macro-F1. Block: the lowest threshold that wrongly blocks at most 1% of harmless posts.
    """
    warn = max(sweep, key=lambda row: row['f1_macro'])['threshold']
    block = min(row['threshold'] for row in sweep if row['false_positive_rate'] <= MAX_BLOCK_FALSE_POSITIVE_RATE)
    return warn, block


def main():
    x_train, y_train = load_split('train', deduplicate=True)
    x_val, y_val = load_split('val')
    x_test, y_test = load_split('test')

    print(f'Loaded OffensEval 2019 - train: {len(x_train)}, val: {len(x_val)}, test: {len(x_test)}')

    pipeline = build_pipeline()
    pipeline.fit(x_train, y_train)

    val_probs = pipeline.predict_proba(x_val)[:, 1]
    test_probs = pipeline.predict_proba(x_test)[:, 1]

    validation_sweep = [evaluate_split(val_probs, y_val, t) for t in THRESHOLDS]
    warn, block = choose_thresholds(validation_sweep)
    train_probs = pipeline.predict_proba(x_train)[:, 1]
    test_results = {'warn': evaluate_split(test_probs, y_test, warn), 'block': evaluate_split(test_probs, y_test, block)}

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, MODEL_PATH, compress=3)

    report = {
        'dataset': 'OffensEval 2019 (OLID / TweetEval offensive)',
        'model': 'TF-IDF (word 1-2 grams + char_wb 3-5 grams) + LogisticRegression (balanced)',
        'splits': {
            'train_rows': len(x_train),
            'train_offensive': sum(y_train),
            'val_rows': len(x_val),
            'val_offensive': sum(y_val),
            'test_rows': len(x_test),
            'test_offensive': sum(y_test),
        },
        'chosen_thresholds': {'warn': warn, 'block': block},
        'threshold_rule': 'Chosen on validation. Warn: best macro-F1. Block: lowest with a false-positive rate of at most 1%.',
        'validation_sweep': validation_sweep,
        'training_at_warn': evaluate_split(train_probs, y_train, warn),
        'test': test_results,
        'test_note': 'An earlier version of this script compared thresholds on this test split, so it is not untouched data.',
        'brier_score': {
            'validation': round(float(brier_score_loss(y_val, val_probs)), 4),
            'test': round(float(brier_score_loss(y_test, test_probs)), 4),
        },
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding='utf-8')

    print(f'Saved model to {MODEL_PATH} ({MODEL_PATH.stat().st_size / 1024:.1f} KB)')
    print(f'Chosen on validation: warn {warn}, block {block}')
    for name, result in test_results.items():
        print(f'Test at {name}:', result)


if __name__ == '__main__':
    main()
