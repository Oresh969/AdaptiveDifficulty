from pathlib import Path

import numpy as np
import pandas as pd

#Настройка генерации данных:
RANDOM_SPEED = 42
SAMPLES_PER_CLASS = 1000

rng = np.random.default_rng(RANDOM_SPEED)

# 2. Признаки модели

FEATURES = [
    "health_percent",
    "damage_per_minute",
    "kills_per_minute",
    "accuracy",
    "enemies_nearby"
]

# 3. Функция генерации игровых ситуаций

def generate_class(label, count, means, stds):
    values = rng.normal(
        loc=means,
        scale=stds,
        size=(count, len(FEATURES))
    )

    data = pd.DataFrame(values, columns=FEATURES)

     # Ограничиваем показатели допустимыми значениями
    data["health_percent"] = data["health_percent"].clip(0, 100)
    data["damage_per_minute"] = data["damage_per_minute"].clip(0, 60)
    data["kills_per_minute"] = data["kills_per_minute"].clip(0, 15)
    data["accuracy"] = data["accuracy"].clip(0, 1)
    data["enemies_nearby"] = data["enemies_nearby"].clip(0, 10)

     # Добавляем целевую переменную
    data["difficulty_level"] = label

    return data

# 4. Генерируем три группы игровых ситуаций

too_easy = generate_class(
    "too_easy",
    SAMPLES_PER_CLASS,
    [88, 4, 9, 0.78, 2],
    [10, 5, 2.2, 0.12, 1.2]
)

balanced = generate_class(
    "balanced",
    SAMPLES_PER_CLASS,
    [62, 18, 5, 0.60, 4],
    [14, 8, 2, 0.16, 1.5]
)

too_hard = generate_class(
    "too_hard",
    SAMPLES_PER_CLASS,
    [28, 34, 2, 0.38, 7],
    [13, 11, 1.5, 0.16, 1.7]
)

# 5. Объединяем данные в один набор

dataset = pd.concat(
    [too_easy, balanced, too_hard],
    ignore_index=True
)

# Перемешиваем строки
dataset = dataset.sample(
    frac=1,
    random_state=RANDOM_SPEED
).reset_index(drop=True)

# 6. Сохраняем CSV-файл

data_dir = Path(__file__).resolve().parents[1] / "data"
data_dir.mkdir(parents=True, exist_ok=True)

file_path = data_dir / "game_sessions.csv"

dataset.to_csv(file_path, index=False)

# 7. Выводим информацию о результате

print("Dataset successfully generated!")
print(f"Total samples: {len(dataset)}")
print(f"Saved to: {file_path}")

print("\nClass distribution:")
print(dataset["difficulty_level"].value_counts())

print("\nFirst five rows:")
print(dataset.head())