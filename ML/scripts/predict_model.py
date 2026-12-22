
from pathlib import Path

import joblib
import pandas as pd


# 1. Загружаем обученную модель

BASE_DIR = Path(__file__).resolve().parents[1]

MODEL_PATH = BASE_DIR / "models" / "random_forest.joblib"

model = joblib.load(MODEL_PATH)


# 2. Создаём тестовые игровые ситуации

scenarios = {
    "Easy situation": {
        "health_percent": 90,
        "damage_per_minute": 4,
        "kills_per_minute": 9,
        "accuracy": 0.80,
        "enemies_nearby": 2
    },

    "Balanced situation": {
        "health_percent": 60,
        "damage_per_minute": 18,
        "kills_per_minute": 5,
        "accuracy": 0.60,
        "enemies_nearby": 4
    },

    "Hard situation": {
        "health_percent": 25,
        "damage_per_minute": 35,
        "kills_per_minute": 2,
        "accuracy": 0.35,
        "enemies_nearby": 7
    }
}


# 3. Проверяем каждую ситуацию

print("ADAPTIVE DIFFICULTY MODEL")
print("=" * 50)

for name, features in scenarios.items():

    # Преобразуем показатели в таблицу
    input_data = pd.DataFrame([features])

    # Получаем предсказание
    prediction = model.predict(input_data)[0]

    # Получаем вероятности классов
    probabilities = model.predict_proba(input_data)[0]

    print(f"\n{name}")
    print("-" * 50)

    print(f"Predicted difficulty: {prediction}")

    print("\nClass probabilities:")

    for class_name, probability in zip(
        model.classes_,
        probabilities
    ):
        print(f"{class_name}: {probability * 100:.2f}%")


print("\nPrediction completed!")
