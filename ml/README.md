# Offensive language model

This folder trains and tests the model that checks English messages.

## Data

We use OffensEval 2019 (OLID). These are English tweets, not student messages.

| Part | Posts | Offensive |
|---|---|---|
| Training | 11,837 | 3,923 (33.1%) |
| Validation | 1,324 | 459 (34.7%) |
| Test | 860 | 240 (27.9%) |

We removed 79 double posts from the training part. We also remove names, links and # signs from every post.

## Model

The model counts words and parts of words (TF-IDF) and uses logistic regression. It gives a score from 0 to 1. A higher score means more offensive.

## Limits for warning and blocking

We chose both limits on the validation part:

- **Warn at 0.50:** the best balance between the two classes (macro-F1).
- **Block at 0.85:** at most 1% of the harmless posts are blocked.

Then we measured the test part with these two limits. An earlier version of the script compared limits on the test part, so the test part was not completely new to us.

## Weak points

- It finds only 15.8% of the offensive test posts at the block limit.
- It sometimes flags harmless text, for example "This assignment sucks".
- It works better on its training data (0.913) than on new data (0.719 on validation).
- We did not test it on student messages.

## Run it

```
python ml/download_dataset.py
python ml/train_offensive_model.py
python ml/benchmark_latency.py
```

The training saves the model in `backend/safechat/models` and the results in `ml/evaluation_report.json`. The last script measures the speed.
