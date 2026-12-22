extends RefCounted

## Считает пять признаков модели по событиям текущей игровой сессии.
## Для урона и убийств используется скользящее окно в 60 секунд.
## Пока сессия короче минуты, интенсивность событий пересчитывается на минуту.

const WINDOW_SECONDS: float = 60.0

var elapsed: float = 0.0

var total_shots: int = 0
var total_hits: int = 0
var total_kills: int = 0
var total_damage: float = 0.0

var _shot_times: Array[float] = []
var _hit_times: Array[float] = []
var _kill_times: Array[float] = []
var _damage_times: Array[float] = []
var _damage_values: Array[float] = []


func reset() -> void:
	elapsed = 0.0
	total_shots = 0
	total_hits = 0
	total_kills = 0
	total_damage = 0.0
	_shot_times.clear()
	_hit_times.clear()
	_kill_times.clear()
	_damage_times.clear()
	_damage_values.clear()


func advance(delta: float) -> void:
	if delta > 0.0:
		elapsed += delta


func register_shot() -> void:
	total_shots += 1
	_shot_times.append(elapsed)


func register_hit() -> void:
	total_hits += 1
	_hit_times.append(elapsed)


func register_kill() -> void:
	total_kills += 1
	_kill_times.append(elapsed)


func register_damage(amount: float) -> void:
	if amount <= 0.0:
		return
	total_damage += amount
	_damage_times.append(elapsed)
	_damage_values.append(amount)


func get_features(health_percent: float, enemies_nearby: int) -> Dictionary:
	_prune_window()

	# До истечения минуты наблюдаемый интервал равен прошедшему времени.
	var observation_time: float = clampf(elapsed, 1.0, WINDOW_SECONDS)
	var damage_sum: float = 0.0
	for value in _damage_values:
		damage_sum += value

	var damage_per_minute: float = damage_sum * 60.0 / observation_time
	var kills_per_minute: float = float(_kill_times.size()) * 60.0 / observation_time
	var accuracy: float = 0.0
	if not _shot_times.is_empty():
		accuracy = clampf(float(_hit_times.size()) / float(_shot_times.size()), 0.0, 1.0)

	return {
		"health_percent": clampf(health_percent, 0.0, 100.0),
		"damage_per_minute": maxf(damage_per_minute, 0.0),
		"kills_per_minute": maxf(kills_per_minute, 0.0),
		"accuracy": accuracy,
		"enemies_nearby": maxi(enemies_nearby, 0),
	}


func get_overall_accuracy() -> float:
	if total_shots <= 0:
		return 0.0
	return clampf(float(total_hits) / float(total_shots), 0.0, 1.0)


func _prune_window() -> void:
	var cutoff: float = elapsed - WINDOW_SECONDS
	_prune_times(_shot_times, cutoff)
	_prune_times(_hit_times, cutoff)
	_prune_times(_kill_times, cutoff)
	while not _damage_times.is_empty() and _damage_times[0] < cutoff:
		_damage_times.pop_front()
		_damage_values.pop_front()


func _prune_times(times: Array[float], cutoff: float) -> void:
	while not times.is_empty() and times[0] < cutoff:
		times.pop_front()
