from pathlib import Path

import pandas as pd


# 1. Загружаем набор данных

data_path = Path(__file__).resolve().parents[1] / "data" / "game_sessions.csv"

dataset = pd.read_csv(data_path)

print("DATASET INFORMATION")
print("-" * 40)

print(f"Number of rows: {len(dataset)}")
print(f"Number of columns: {len(dataset.columns)}")

print("\nColumn names:")
print(dataset.columns.tolist())

# 2. Проверяем типы данных и пропуски

print("\nDATA TYPES AND MISSING VALUES")
print("-" * 40)

print(dataset.info())

print("\nMissing values:")
print(dataset.isnull().sum())

# 3. Проверяем дубликаты

print("\nDUPLICATES")
print("-" * 40)

print(f"Duplicate rows: {dataset.duplicated().sum()}")


# 4. Изучаем статистику признаков

print("\nGENERAL STATISTICS")
print("-" * 40)

print(dataset.describe().round(2))

# 5. Изучаем средние значения по классам

print("\nAVERAGE VALUES BY DIFFICULTY")
print("-" * 40)

class_statistics = dataset.groupby("difficulty_level").mean(numeric_only=True)

print(class_statistics.round(2))

# 6. Проверяем количество примеров каждого класса

print("\nCLASS DISTRIBUTION")
print("-" * 40)

print(dataset["difficulty_level"].value_counts())