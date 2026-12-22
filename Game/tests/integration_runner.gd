extends SceneTree

## Сквозная проверка Godot → HTTP → Python/Random Forest → DifficultyController.
## Перед запуском поднимите сервис: start_service.bat (или ML\service\app.py).
## Запуск: Godot --headless --path Game --script res://tests/integration_runner.gd

var _passed: int = 0
var _failed: int = 0


func _initialize() -> void:
	call_deferred("_run")


func _check(condition: bool, message: String) -> void:
	if condition:
		_passed += 1
		print("[PASS] ", message)
	else:
		_failed += 1
		print("[FAIL] ", message)
		push_error("[FAIL] " + message)


func _wait_until(predicate: Callable, max_frames: int = 360) -> bool:
	for _i in range(max_frames):
		if predicate.call():
			return true
		await process_frame
	return predicate.call()


func _run() -> void:
	print("\n--- Интеграция Godot ↔ Python ---")
	var scene: PackedScene = load("res://main.tscn")
	var main: Node2D = scene.instantiate()
	root.add_child(main)
	current_scene = main
	await process_frame

	var online: bool = await _wait_until(func() -> bool: return main._service_online, 360)
	_check(online, "Godot установил связь с Python-сервисом (/health)")
	if not online:
		print("\n=== INTEGRATION TESTS: passed=%d failed=%d ===" % [_passed, _failed])
		quit(1)
		return

	# Останавливаем игровой спавн и движение врагов: проверяем именно обмен с моделью.
	main.spawn_timer = 999999.0
	for enemy in main.enemies:
		if is_instance_valid(enemy):
			enemy.set_physics_process(false)

	var easy_features: Dictionary = {
		"health_percent": 95.0,
		"damage_per_minute": 3.0,
		"kills_per_minute": 9.0,
		"accuracy": 0.85,
		"enemies_nearby": 1,
	}
	_check(main.client.predict(easy_features, main._session_token), "POST /predict для лёгкой ситуации отправлен")
	var got_easy: bool = await _wait_until(func() -> bool: return main._prediction_count >= 1, 180)
	_check(got_easy, "получен ответ модели для лёгкой ситуации")
	_check(str(main._last_prediction.get("label", "")) == "too_easy", "модель классифицировала ситуацию как too_easy")
	_check(float(main._last_prediction.get("confidence", 0.0)) > 0.5, "уверенность модели для too_easy выше 0.5")
	_check(absf(float(main._last_parameters["target_intensity"]) - 1.15) < 0.0001, "too_easy повысила целевую интенсивность до 1.15")

	var hard_features: Dictionary = {
		"health_percent": 25.0,
		"damage_per_minute": 35.0,
		"kills_per_minute": 2.0,
		"accuracy": 0.35,
		"enemies_nearby": 7,
	}
	_check(main.client.predict(hard_features, main._session_token), "POST /predict для сложной ситуации отправлен")
	var got_hard: bool = await _wait_until(func() -> bool: return main._prediction_count >= 2, 180)
	_check(got_hard, "получен ответ модели для сложной ситуации")
	_check(str(main._last_prediction.get("label", "")) == "too_hard", "модель классифицировала ситуацию как too_hard")
	_check(absf(float(main._last_parameters["target_intensity"]) - 0.95) < 0.0001, "too_hard снизила целевую интенсивность с 1.15 до 0.95")

	# Проверяем автоматический цикл: заполняем статистику, ускоряя warm-up.
	main.stats.reset()
	main.stats.elapsed = 60.0
	main.stats.register_shot()
	main.stats.register_hit()
	for _i in range(10):
		main.stats.register_kill()
	main._next_prediction_time = 0.0
	main.session_time = maxf(main.session_time, main.WARMUP_SECONDS)
	var before_count: int = main._prediction_count
	var auto_sent: bool = await _wait_until(func() -> bool: return main._prediction_count > before_count, 240)
	_check(auto_sent, "автоматический цикл сам отправил статистику после warm-up")
	_check(str(main._last_prediction.get("label", "")) == "too_easy", "по реальным признакам сессии автоматика получила too_easy")
	_check(float(main._last_parameters["target_intensity"]) > 0.95, "автоматическое предсказание снова повысило целевую интенсивность")

	# Даём контроллеру время плавно изменить параметры и проверяем применение к врагу.
	await _wait_until(func() -> bool: return absf(float(main._last_parameters["intensity"]) - float(main._last_parameters["target_intensity"])) < 0.01, 240)
	_check(absf(float(main._last_parameters["enemy_speed"]) - 120.0 * float(main._last_parameters["intensity"])) < 0.001, "скорость врага пересчитана по текущей интенсивности")
	if not main.enemies.is_empty() and is_instance_valid(main.enemies[0]):
		var enemy: CharacterBody2D = main.enemies[0]
		_check(absf(enemy.move_speed - float(main._last_parameters["enemy_speed"])) < 0.001, "новые параметры применены к активному врагу")
		_check(absf(enemy.attack_damage - float(main._last_parameters["attack_damage"])) < 0.001, "урон врага соответствует решению модели")

	print("\n=== INTEGRATION TESTS: passed=%d failed=%d ===" % [_passed, _failed])
	main.queue_free()
	await process_frame
	current_scene = null
	quit(1 if _failed > 0 else 0)
