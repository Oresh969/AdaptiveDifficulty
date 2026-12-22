"""Генерация иллюстраций для пояснительной записки из реальных данных проекта."""

from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
import numpy as np
import pandas as pd


IMAGES_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = IMAGES_DIR.parents[1]
ML_DIR = PROJECT_ROOT / "ML"
RESULTS_DIR = ML_DIR / "results"

DPI = 200
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "axes.titlesize": 14,
        "axes.titleweight": "bold",
        "axes.labelsize": 12,
        "axes.edgecolor": "#b8c2cc",
        "axes.grid": True,
        "grid.color": "#dfe5eb",
        "grid.linewidth": 0.8,
        "xtick.color": "#2d3748",
        "ytick.color": "#2d3748",
        "text.color": "#1a202c",
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    }
)


def save(fig: plt.Figure, name: str) -> None:
    path = IMAGES_DIR / name
    fig.savefig(path, dpi=DPI, bbox_inches="tight", pad_inches=0.18, facecolor="white")
    plt.close(fig)
    print(f"[OK] {path}")


def draw_architecture() -> None:
    fig, ax = plt.subplots(figsize=(12.4, 7.8))
    ax.set_xlim(0, 120)
    ax.set_ylim(0, 78)
    ax.axis("off")

    def box(x, y, w, h, title, lines, face, edge, title_size=14.5):
        patch = FancyBboxPatch(
            (x, y), w, h,
            boxstyle="round,pad=0.3,rounding_size=1.7",
            linewidth=2.0, edgecolor=edge, facecolor=face, zorder=2,
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h - 2.2, title, ha="center", va="top",
                fontsize=title_size, fontweight="bold", color="#1a202c", zorder=3)
        ax.text(x + w / 2, y + (h - 6.1) / 2, "\n".join(lines), ha="center", va="center",
                fontsize=10.8, color="#2d3748", linespacing=1.45, zorder=3)

    def arrow(start, end, label="", label_pos=None, ha="center", label_size=9.2):
        ax.add_patch(
            FancyArrowPatch(
                start, end, arrowstyle="-|>", mutation_scale=20,
                linewidth=2.2, color="#4a5568", zorder=1,
                shrinkA=0, shrinkB=0,
            )
        )
        if label:
            ax.text(*(label_pos or ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 1.0)),
                    label, ha=ha, va="bottom", fontsize=label_size, color="#4a5568", zorder=4,
                    linespacing=1.15, bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.95))

    # Верхний ряд: игра → телеметрия → HTTP-клиент.
    box(2, 49, 29, 21, "Godot: игровой цикл",
        ["Player • Enemy • Bullet", "движение, выстрелы, урон", "спавн врагов и HUD"],
        "#e7f1fb", "#2b6cb0", title_size=13.5)
    box(43, 49, 29, 21, "StatsTracker",
        ["5 признаков игрока", "скользящее окно 60 с", "warm-up 4 с"],
        "#e6f7f3", "#27766b")
    box(84, 49, 34, 21, "DifficultyClient",
        ["HTTP-клиент Godot", "опрос сервиса каждые 2 с", "асинхронный HTTPRequest"],
        "#eee9fb", "#6b46c1")

    # Нижний ряд: параметры ← контроллер ← Python-сервис.
    box(1, 13, 27, 22, "Параметры врагов",
        ["скорость и урон врага", "интервал атаки", "интервал и лимит спавна"],
        "#fff1e8", "#c05621")
    box(42, 13, 30, 22, "DifficultyController",
        ["too_easy: цель +0.15", "too_hard: цель −0.20", "balanced: удержание", "плавно 0.25 ед/с", "границы 0.65…1.45"],
        "#fdf3d8", "#a16207", title_size=13.2)
    box(87, 13, 30, 22, "Python-сервис",
        ["127.0.0.1:8765", "GET /health", "POST /predict", "Random Forest → класс"],
        "#e7f5ec", "#2f855a")

    # Стрелки основного замкнутого контура.
    arrow((31.4, 59.5), (42.6, 59.5), "события\nигрока", (37.0, 61.0))
    arrow((72.4, 59.5), (83.6, 59.5), "5 признаков\nв JSON", (78.0, 61.0))
    arrow((101.0, 48.7), (101.0, 35.7), "HTTP-запрос\n/predict", (103.0, 42.2), ha="left")
    arrow((86.6, 21.8), (72.4, 21.8), "класс + вероятности", (79.5, 23.0), label_size=8.3)
    arrow((41.6, 21.8), (28.4, 21.8), "I → параметры", (35.0, 23.0), label_size=8.8)
    arrow((16.5, 35.5), (16.5, 48.6), "обратное\nвоздействие", (18.3, 42.0), ha="left")

    # Поясняющая сноска о происхождении модели.
    ax.text(
        60, 4.0,
        "Python-сервис запускается start_service.bat и загружает обученную модель ML/models/random_forest.joblib;\n"
        "Godot и Python взаимодействуют локально по HTTP, не блокируя игровой цикл.",
        ha="center", va="center", fontsize=10.2, color="#4a5568", linespacing=1.45,
        bbox=dict(boxstyle="round,pad=0.55", fc="#f7fafc", ec="#cbd5e0", lw=1.2),
    )
    save(fig, "architecture.png")


def draw_feature_importance() -> None:
    tree = joblib.load(ML_DIR / "models" / "decision_tree.joblib")
    forest = joblib.load(ML_DIR / "models" / "random_forest.joblib")
    names = list(tree.feature_names_in_)
    labels = [
        "Здоровье\n(health_percent)",
        "Получаемый урон\n(damage_per_minute)",
        "Убийства\n(kills_per_minute)",
        "Точность\n(accuracy)",
        "Враги рядом\n(enemies_nearby)",
    ]
    dt = np.array([tree.feature_importances_[names.index(n)] for n in names])
    rf = np.array([forest.feature_importances_[names.index(n)] for n in names])

    fig, ax = plt.subplots(figsize=(10.6, 5.8))
    y = np.arange(len(names))
    h = 0.36
    bars_dt = ax.barh(y - h / 2, dt, height=h, color="#6b9bd1", edgecolor="#2b6cb0", linewidth=0.8, label="Decision Tree")
    bars_rf = ax.barh(y + h / 2, rf, height=h, color="#2f9e83", edgecolor="#1d6b59", linewidth=0.8, label="Random Forest")
    for bars in (bars_dt, bars_rf):
        for rect in bars:
            value = rect.get_width()
            ax.text(value + 0.007, rect.get_y() + rect.get_height() / 2, f"{value:.3f}",
                    va="center", ha="left", fontsize=10.5, color="#1a202c")
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 0.54)
    ax.set_xlabel("Вклад признака (доля уменьшения неопределённости)")
    ax.set_title("Важность признаков в обученных моделях")
    ax.xaxis.grid(True)
    ax.yaxis.grid(False)
    ax.legend(loc="lower right", frameon=True, facecolor="white", edgecolor="#cbd5e0")
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    save(fig, "feature_importance.png")


def draw_class_profiles() -> None:
    df = pd.read_csv(ML_DIR / "data" / "game_sessions.csv")
    order = ["too_easy", "balanced", "too_hard"]
    colors = {"too_easy": "#3aaf85", "balanced": "#e0a526", "too_hard": "#d9534f"}
    labels = {"too_easy": "Too Easy", "balanced": "Balanced", "too_hard": "Too Hard"}
    features = [
        ("health_percent", "Здоровье, %", "{:.1f}"),
        ("damage_per_minute", "Получаемый урон в минуту", "{:.1f}"),
        ("kills_per_minute", "Убийства в минуту", "{:.2f}"),
        ("accuracy", "Точность стрельбы (доля)", "{:.3f}"),
        ("enemies_nearby", "Врагов поблизости", "{:.2f}"),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(12.2, 7.5))
    axes_flat = axes.flatten()
    x = np.arange(len(order))
    for ax, (column, title, fmt) in zip(axes_flat, features):
        means = [df.loc[df["difficulty_level"] == cls, column].mean() for cls in order]
        bars = ax.bar(x, means, width=0.62, color=[colors[c] for c in order], edgecolor="#334155", linewidth=0.7)
        for rect, value in zip(bars, means):
            ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + max(means) * 0.03,
                    fmt.format(value), ha="center", va="bottom", fontsize=10.5, fontweight="bold")
        ax.set_title(title, fontsize=12.2)
        ax.set_xticks(x, [labels[c] for c in order], fontsize=10)
        ax.set_ylim(0, max(means) * 1.22)
        ax.yaxis.grid(True)
        ax.xaxis.grid(False)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    legend_handles = [plt.Rectangle((0, 0), 1, 1, color=colors[c], ec="#334155", lw=0.7) for c in order]
    axes_flat[-1].axis("off")
    axes_flat[-1].legend(legend_handles, ["Too Easy — слишком легко", "Balanced — сбалансированно", "Too Hard — слишком сложно"],
                          loc="center", fontsize=11.2, title="Классы сложности", title_fontsize=12.2, frameon=True,
                          facecolor="#f8fafc", edgecolor="#cbd5e0")
    fig.suptitle("Средние значения признаков по классам (по 1000 примеров)", fontsize=15.5, fontweight="bold", y=1.015)
    fig.tight_layout()
    save(fig, "class_profiles.png")


def draw_adaptation_dynamics() -> None:
    profiles = {
        "strong": {"title": "Сильный (strong)", "color": "#1f5fbf", "note": "too_easy × 11 · I → 1.45"},
        "average": {"title": "Средний (average)", "color": "#14866d", "note": "too_easy × 2, balanced × 14 · I = 1.30"},
        "weak": {"title": "Слабый (weak)", "color": "#d97706", "note": "balanced → too_hard · гибель 8.0 с"},
        "passive": {"title": "Пассивный (passive)", "color": "#7c3aed", "note": "balanced → too_hard · гибель 8.0 с"},
    }
    fig, axes = plt.subplots(2, 2, figsize=(12.4, 7.4), sharey=True)
    for ax, (key, info) in zip(axes.flatten(), profiles.items()):
        series = pd.read_csv(RESULTS_DIR / f"simulation_{key}_timeseries.csv")
        predictions = pd.read_csv(RESULTS_DIR / f"simulation_{key}_predictions.csv")
        color = info["color"]
        ax.plot(series["time_s"], series["target_intensity"], color=color, linewidth=1.9, linestyle="--", label="Целевая интенсивность")
        ax.plot(series["time_s"], series["intensity"], color=color, linewidth=2.7, linestyle="-", label="Текущая интенсивность")
        ax.scatter(predictions["time_s"], predictions["target_intensity"], s=34, color=color, edgecolor="white", linewidth=0.8, zorder=5, label="Решение модели")
        ax.axhline(0.65, color="#94a3b8", linewidth=1.0, linestyle=":")
        ax.axhline(1.45, color="#94a3b8", linewidth=1.0, linestyle=":")
        ax.set_title(f"{info['title']}\n{info['note']}", fontsize=12.4, color="#1a202c")
        ax.set_xlim(0, max(series["time_s"].max() + 0.6, 9.0))
        ax.set_ylim(0.60, 1.52)
        ax.set_xlabel("Время сессии, с")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        if key == "strong":
            ax.set_ylabel("Интенсивность сложности I")
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, fontsize=11.5, bbox_to_anchor=(0.5, -0.02))
    fig.suptitle("Динамика адаптации сложности в автоматизированных сессиях", fontsize=15.5, fontweight="bold", y=1.01)
    fig.tight_layout(rect=(0, 0.045, 1, 0.98))
    save(fig, "adaptation_dynamics.png")


def main() -> None:
    draw_architecture()
    draw_feature_importance()
    draw_class_profiles()
    draw_adaptation_dynamics()


if __name__ == "__main__":
    main()
