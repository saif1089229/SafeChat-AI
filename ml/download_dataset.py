"""Download the OffensEval 2019 (OLID / TweetEval offensive) dataset into ml/data/."""

import csv
from pathlib import Path
from urllib.request import urlopen

BASE_URL = 'https://raw.githubusercontent.com/cardiffnlp/tweeteval/main/datasets/offensive'
DATA_DIR = Path(__file__).parent / 'data'
SPLITS = ('train', 'val', 'test')


def fetch_lines(filename: str) -> list[str]:
    with urlopen(f'{BASE_URL}/{filename}', timeout=30) as response:
        return response.read().decode('utf-8').splitlines()


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for split in SPLITS:
        texts = fetch_lines(f'{split}_text.txt')
        labels = fetch_lines(f'{split}_labels.txt')
        if len(texts) != len(labels):
            raise RuntimeError(f'Mismatch in {split}: {len(texts)} texts vs {len(labels)} labels')
        out_path = DATA_DIR / f'offenseval_{split}.csv'
        with out_path.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['text', 'label'])
            for text, label in zip(texts, labels):
                writer.writerow([text, int(label)])
        offensive = sum(int(label) for label in labels)
        print(f'Saved {out_path.name}: {len(texts)} rows ({offensive} offensive, {len(texts) - offensive} not offensive)')


if __name__ == '__main__':
    main()
