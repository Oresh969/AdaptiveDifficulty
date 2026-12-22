"""Дополнительная проверка устойчивости моделей: стратифицированная 5-блочная CV.

Скрипт не заменяет исходное обучение и не перезаписывает сохранённые модели:
он лишь повторно обучает модели с теми же гиперпараметрами на пяти разбиениях
и сохраняет точность каждого фолда в ML/results/cross_validation.json.
"""

from pathlib import Path

import json

import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedKFold, cross_validate
from sklearn.tree import DecisionTreeClassifier


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_PATH = BASE_DIR / "data" / "game_sessions.csv"
RESULT_PATH = BASE_DIR / "results" / "cross_validation.json"


def main() -> None:
    dataset = pd.read_csv(DATA_PATH)
    features = dataset.drop(columns=["difficulty_level"])
    target = dataset["difficulty_level"]

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    models = {
        "decision_tree": (
            "Decision Tree",
            DecisionTreeClassifier(random_state=42),
        ),
        "random_forest": (
            "Random Forest",
            RandomForestClassifier(n_estimators=200, random_state=42, n_jobs=-1),
        ),
    }

    report = {
        "dataset": str(DATA_PATH.relative_to(BASE_DIR)),
        "samples": int(len(dataset)),
        "cv": {
            "splitter": "StratifiedKFold",
            "n_splits": 5,
            "shuffle": True,
            "random_state": 42,
            "scoring": "accuracy",
        },
        "models": {},
    }

    for key, (display_name, model) in models.items():
        scores = cross_validate(model, features, target, cv=cv, scoring="accuracy")
        folds = [float(value) for value in scores["test_score"]]
        mean = sum(folds) / len(folds)
        std_population = (sum((value - mean) ** 2 for value in folds) / len(folds)) ** 0.5
        report["models"][key] = {
            "name": display_name,
            "fold_accuracies": folds,
            "mean_accuracy": mean,
            "std_population": std_population,
        }
        print(
            f"{display_name}: folds={[round(value, 4) for value in folds]}, "
            f"mean={mean:.4f}, std={std_population:.4f}"
        )

    RESULT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Saved: {RESULT_PATH}")


if __name__ == "__main__":
    main()
