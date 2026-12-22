extends RefCounted

## Преобразует класс ситуации от ML-модели в целевой уровень интенсивности
## и плавно применяет его к параметрам врагов. Значения ограничены сверху и снизу.

const MIN_INTENSITY: float = 0.65
const MAX_INTENSITY: float = 1.45
const STEP_UP: float = 0.15
const STEP_DOWN: float = 0.20
const SMOOTHING_SPEED: float = 0.25

const BASE_ENEMY_SPEED: float = 120.0
const BASE_ATTACK_DAMAGE: float = 10.0
const BASE_ATTACK_INTERVAL: float = 1.0
const BASE_SPAWN_INTERVAL: float = 2.6
const BASE_MAX_ENEMIES: int = 4
const MIN_ENEMIES: int = 2
const MAX_ENEMIES: int = 8

var current_intensity: float = 1.0
var target_intensity: float = 1.0
var last_label: String = ""
var prediction_count: int = 0


func reset() -> void:
	current_intensity = 1.0
	target_intensity = 1.0
	last_label = ""
	prediction_count = 0


func apply_prediction(label: String) -> Dictionary:
	prediction_count += 1
	last_label = label
	match label:
		"too_easy":
			target_intensity = clampf(target_intensity + STEP_UP, MIN_INTENSITY, MAX_INTENSITY)
		"too_hard":
			target_intensity = clampf(target_intensity - STEP_DOWN, MIN_INTENSITY, MAX_INTENSITY)
		"balanced":
			# Текущий комфортный уровень удерживается без скачка.
			pass
	return get_parameters()


func update(delta: float) -> Dictionary:
	if delta > 0.0:
		current_intensity = move_toward(
			current_intensity,
			target_intensity,
			SMOOTHING_SPEED * delta
		)
	return get_parameters()


func get_parameters() -> Dictionary:
	return {
		"intensity": current_intensity,
		"target_intensity": target_intensity,
		"enemy_speed": BASE_ENEMY_SPEED * current_intensity,
		"attack_damage": BASE_ATTACK_DAMAGE * current_intensity,
		"attack_interval": BASE_ATTACK_INTERVAL / sqrt(current_intensity),
		"spawn_interval": BASE_SPAWN_INTERVAL / current_intensity,
		"max_enemies": clampi(
			roundi(float(BASE_MAX_ENEMIES) * current_intensity),
			MIN_ENEMIES,
			MAX_ENEMIES
		),
	}
