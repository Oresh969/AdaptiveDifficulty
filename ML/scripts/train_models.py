
from pathlib import Path

import joblib
import pandas as pd

from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier

from sklearn.metrics import (
    accuracy_score,
    classification_report,
    ConfusionMatrixDisplay
)

import matplotlib.pyplot as plt


# 1. Определяем пути к файлам

BASE_DIR = Path(__file__).resolve().parents[1]

DATA_PATH = BASE_DIR / "data" / "game_sessions.csv"
MODEL_DIR = BASE_DIR / "models"
RESULTS_DIR = BASE_DIR / "results"

MODEL_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


# 2. Загружаем данные

dataset = pd.read_csv(DATA_PATH)

X = dataset.drop(columns=["difficulty_level"])
y = dataset["difficulty_level"]

print("Dataset loaded successfully!")
print(f"Total samples: {len(dataset)}")


# 3. Разделяем данные на обучающую и тестовую выборки

X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.2,
    random_state=42,
    stratify=y
)

print("\nDATA SPLIT")
print(f"Training samples: {len(X_train)}")
print(f"Testing samples: {len(X_test)}")


# 4. Создаём модели

models = {
    "Decision Tree": DecisionTreeClassifier(
        random_state=42
    ),

    "Random Forest": RandomForestClassifier(
        n_estimators=200,
        random_state=42,
        n_jobs=-1
    )
}


# 5. Обучаем и оцениваем модели

class_order = ["too_easy", "balanced", "too_hard"]

for name, model in models.items():

    print("\n" + "=" * 50)
    print(name.upper())
    print("=" * 50)

    # Обучение
    model.fit(X_train, y_train)

    # Предсказания
    train_predictions = model.predict(X_train)
    test_predictions = model.predict(X_test)

    # Оценка точности
    train_accuracy = accuracy_score(
        y_train,
        train_predictions
    )

    test_accuracy = accuracy_score(
        y_test,
        test_predictions
    )

    print(f"\nTraining accuracy: {train_accuracy:.4f}")
    print(f"Testing accuracy: {test_accuracy:.4f}")

    # Подробный отчёт
    print("\nClassification report:")

    print(
        classification_report(
            y_test,
            test_predictions,
            labels=class_order,
            target_names=class_order,
            zero_division=0
        )
    )

    # Матрица ошибок
    display = ConfusionMatrixDisplay.from_predictions(
        y_test,
        test_predictions,
        labels=class_order,
        display_labels=class_order,
        cmap="Blues"
    )

    display.ax_.set_title(f"{name} - Confusion Matrix")
    display.figure_.tight_layout()

    image_name = name.lower().replace(" ", "_")
    display.figure_.savefig(
        RESULTS_DIR / f"{image_name}_confusion_matrix.png",
        dpi=150
    )

    plt.close(display.figure_)

    # Сохраняем обученную модель
    model_path = MODEL_DIR / f"{image_name}.joblib"

    joblib.dump(model, model_path)

    print(f"Model saved: {model_path}")

    # Важность признаков
    feature_importance = pd.Series(
        model.feature_importances_,
        index=X.columns
    ).sort_values(ascending=False)

    print("\nFeature importance:")
    print(feature_importance.round(3))


print("\nAll models trained successfully!")
