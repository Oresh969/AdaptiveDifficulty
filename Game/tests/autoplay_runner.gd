extends SceneTree

## Автоматизированная игровая сессия для воспроизводимой проверки адаптации.
## Бот стреляет в ближайшего врага; профиль задаёт темп и разброс прицела.
## Результаты: ML/results/simulation_<profile>_timeseries.csv и _predictions.csv.
##
## Пример:
##   Godot --headless --path Game --script res://tests/autoplay_runner.gd -- --profile=strong --duration=30

const PROFILES: Dictionary = {
	"strong": {"name": "Сильный игрок (точный автоматический прицел)", "fire_interval": 0.18, "aim_spread": 0.012},
	"average": {"name": "Средний игрок (умеренный разброс и темп)", "fire_interval": 0.32, "aim_spread": 0.18},
	"weak": {"name": "Слабый игрок (редкая неточная стрельба)", "fire_interval": 0.65, "aim_spread": 1.35},
	"passive": {"name": "Пассивный игрок (не стреляет)", "fire_interval": 0.0, "aim_spread": 0.0},
}

var _main: Node2D
var _profile: String = "strong"
var _duration: float = 30.0
var _seed: int = 20261222
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()
var _bot_cooldown: float = 0.0
var _sample_accum: float = 0.0
var _next_prediction_logged: int = 1
var _last_session_time: float = 0.0
var _series: FileAccess
var _predictions: FileAccess


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--profile="):
			_profile = arg.trim_prefix("--profile=")
		elif arg.begins_with("--duration="):
			_duration = maxf(float(arg.trim_prefix("--duration=")), 1.0)
		elif arg.begins_with("--seed="):
			_seed = int(arg.trim_prefix("--seed="))
	call_deferred("_run")


func _wait_until(predicate: Callable, max_frames: int = 360) -> bool:
	for _i in range(max_frames):
		if predicate.call():
			return true
		await process_frame
	return predicate.call()


func _run() -> void:
	if not PROFILES.has(_profile):
		print("[AUTOPLAY] неизвестный профиль: ", _profile)
		quit(2)
		return

	_rng.seed = _seed
	var settings: Dictionary = PROFILES[_profile]
	var scene: PackedScene = load("res://main.tscn")
	_main = scene.instantiate()
	root.add_child(_main)
	current_scene = _main
	await process_frame
	# Фиксируем последовательность спавна для воспроизводимости эксперимента.
	_main._rng.seed = _seed
	_main.start_session()
	await process_frame

	var online: bool = await _wait_until(func() -> bool: return _main._service_online, 360)
	if not online:
		print("[AUTOPLAY] нет связи с ML-сервисом. Запустите start_service.bat.")
		_main.queue_free()
		quit(1)
		return

	var results_dir: String = ProjectSettings.globalize_path("res://").path_join("../ML/results").simplify_path()
	DirAccess.make_dir_recursive_absolute(results_dir)
	var series_path: String = results_dir.path_join("simulation_%s_timeseries.csv" % _profile)
	var predictions_path: String = results_dir.path_join("simulation_%s_predictions.csv" % _profile)
	_series = FileAccess.open(series_path, FileAccess.WRITE)
	_predictions = FileAccess.open(predictions_path, FileAccess.WRITE)
	if _series == null or _predictions == null:
		print("[AUTOPLAY] не удалось открыть CSV-файлы в ", results_dir)
		_main.queue_free()
		quit(1)
		return

	_series.store_csv_line(PackedStringArray([
		"time_s", "health_percent", "total_kills", "total_shots", "total_hits",
		"accuracy_window", "kills_per_min", "damage_per_min", "enemies_nearby",
		"enemy_speed", "attack_damage", "attack_interval", "spawn_interval",
		"max_enemies", "intensity", "target_intensity", "last_label", "confidence",
		"predictions",
	]))
	_predictions.store_csv_line(PackedStringArray([
		"prediction_no", "time_s", "label", "confidence", "prob_balanced",
		"prob_too_easy", "prob_too_hard", "health_percent", "damage_per_minute",
		"kills_per_minute", "accuracy", "enemies_nearby", "intensity",
		"target_intensity", "enemy_speed", "attack_damage", "attack_interval",
		"spawn_interval", "max_enemies",
	]))

	print("[AUTOPLAY] профиль: %s | темп: %.2f с | разброс: %.3f рад | seed=%d" % [
		str(settings["name"]), float(settings["fire_interval"]), float(settings["aim_spread"]), _seed
	])
	_last_session_time = _main.session_time
	next_sample_time = _main.session_time
	_bot_cooldown = 0.0

	while true:
		await process_frame
		if not _main.session_active:
			_log_series()
			break

		var delta: float = maxf(_main.session_time - _last_session_time, 0.0)
		_last_session_time = _main.session_time

		if delta > 0.0:
			_bot_cooldown -= delta
			if _bot_cooldown <= 0.0 and float(settings["fire_interval"]) > 0.0:
				if _fire_at_nearest(float(settings["aim_spread"])):
					_bot_cooldown = float(settings["fire_interval"])

		_log_new_predictions()

		if _main.session_time >= next_sample_time:
			_log_series()
			next_sample_time += 0.25

		if _main.session_time >= _duration:
			_log_series()
			break

	_print_summary()
	_series.close()
	_predictions.close()
	_main.queue_free()
	await process_frame
	current_scene = null
	quit(0)


var next_sample_time: float = 0.0


func _fire_at_nearest(aim_spread: float) -> bool:
	var target: Node2D = null
	var best_distance: float = INF
	for enemy in _main.enemies:
		if is_instance_valid(enemy) and not enemy.is_dead:
			var distance: float = enemy.global_position.distance_squared_to(_main.player.global_position)
			if distance < best_distance:
				best_distance = distance
				target = enemy
	if target == null:
		return false

	var direction: Vector2 = target.global_position - _main.player.global_position
	if direction.length_squared() < 0.001:
		return false
	# Ошибка прицела задаётся в радианах и имитирует неточность человека.
	var error: float = _rng.randf_range(-aim_spread, aim_spread) if aim_spread > 0.0 else 0.0
	_main.player.fire(direction.normalized().rotated(error))
	return true


func _log_new_predictions() -> void:
	while _next_prediction_logged <= _main._prediction_count:
		if _main._last_prediction.is_empty() or _main._last_sent_features.is_empty():
			return
		var prediction: Dictionary = _main._last_prediction
		var probabilities: Dictionary = prediction.get("probabilities", {})
		var features: Dictionary = _main._last_sent_features
		var parameters: Dictionary = _main._last_parameters
		_predictions.store_csv_line(PackedStringArray([
			str(_next_prediction_logged),
			"%.3f" % _main._last_prediction_time,
			str(prediction.get("label", "")),
			"%.6f" % float(prediction.get("confidence", 0.0)),
			"%.6f" % float(probabilities.get("balanced", 0.0)),
			"%.6f" % float(probabilities.get("too_easy", 0.0)),
			"%.6f" % float(probabilities.get("too_hard", 0.0)),
			"%.4f" % float(features["health_percent"]),
			"%.4f" % float(features["damage_per_minute"]),
			"%.4f" % float(features["kills_per_minute"]),
			"%.4f" % float(features["accuracy"]),
			str(int(features["enemies_nearby"])),
			"%.4f" % float(parameters["intensity"]),
			"%.4f" % float(parameters["target_intensity"]),
			"%.4f" % float(parameters["enemy_speed"]),
			"%.4f" % float(parameters["attack_damage"]),
			"%.4f" % float(parameters["attack_interval"]),
			"%.4f" % float(parameters["spawn_interval"]),
			str(int(parameters["max_enemies"])),
		]))
		_next_prediction_logged += 1


func _log_series() -> void:
	var features: Dictionary = _main.stats.get_features(_main._health_percent(), _main._count_enemies_nearby())
	var parameters: Dictionary = _main._last_parameters
	var label: String = str(_main._last_prediction.get("label", ""))
	var confidence: float = float(_main._last_prediction.get("confidence", 0.0))
	_series.store_csv_line(PackedStringArray([
		"%.3f" % _main.session_time,
		"%.3f" % float(features["health_percent"]),
		str(_main.stats.total_kills),
		str(_main.stats.total_shots),
		str(_main.stats.total_hits),
		"%.4f" % float(features["accuracy"]),
		"%.4f" % float(features["kills_per_minute"]),
		"%.4f" % float(features["damage_per_minute"]),
		str(int(features["enemies_nearby"])),
		"%.3f" % float(parameters["enemy_speed"]),
		"%.3f" % float(parameters["attack_damage"]),
		"%.4f" % float(parameters["attack_interval"]),
		"%.4f" % float(parameters["spawn_interval"]),
		str(int(parameters["max_enemies"])),
		"%.4f" % float(parameters["intensity"]),
		"%.4f" % float(parameters["target_intensity"]),
		label,
		"%.4f" % confidence,
		str(_main._prediction_count),
	]))
	_series.flush()


func _print_summary() -> void:
	print("[AUTOPLAY] профиль=%s время=%.1f здоровья=%.0f убито=%s выстрелов=%s попаданий=%s урон=%.0f решений=%d интенсивность=%.2f->%.2f активна=%s" % [
		_profile,
		_main.session_time,
		_main.player.current_health,
		str(_main.stats.total_kills),
		str(_main.stats.total_shots),
		str(_main.stats.total_hits),
		_main.stats.total_damage,
		_main._prediction_count,
		float(_main._last_parameters["intensity"]),
		float(_main._last_parameters["target_intensity"]),
		str(_main.session_active),
	])
