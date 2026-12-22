extends SceneTree

## Автономные тесты игровых расчётов и базового игрового процесса.
## Запуск из корня проекта:
##   C:\Users\ОЛЕG\Desktop\GODOT\Godot_v4.8-stable_win64.exe --headless --path Game --script res://tests/test_runner.gd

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


func _approx(actual: float, expected: float, epsilon: float = 0.0001) -> bool:
	return absf(actual - expected) <= epsilon


func _run() -> void:
	_test_stats_tracker()
	_test_difficulty_controller()
	await _test_gameplay()
	print("\n=== GODOT TESTS: passed=%d failed=%d ===" % [_passed, _failed])
	quit(1 if _failed > 0 else 0)


func _test_stats_tracker() -> void:
	print("\n--- StatsTracker ---")
	var tracker: RefCounted = load("res://stats_tracker.gd").new()

	var empty: Dictionary = tracker.get_features(100.0, 0)
	_check(_approx(float(empty["accuracy"]), 0.0), "точность без выстрелов равна 0")
	_check(_approx(float(empty["damage_per_minute"]), 0.0), "урон без событий равен 0")

	tracker.register_shot()
	tracker.register_hit()
	tracker.register_shot()
	tracker.advance(10.0)
	tracker.register_damage(15.0)
	tracker.register_damage(-5.0)
	tracker.register_damage(0.0)
	tracker.register_kill()

	var data: Dictionary = tracker.get_features(80.0, 3)
	_check(_approx(float(data["health_percent"]), 80.0), "health_percent передаётся в модель")
	_check(_approx(float(data["accuracy"]), 0.5), "accuracy = попадания / выстрелы = 0.5")
	_check(_approx(float(data["damage_per_minute"]), 90.0), "урон экстраполируется на минуту: 15 за 10 с = 90/мин")
	_check(_approx(float(data["kills_per_minute"]), 6.0), "убийства экстраполируются на минуту: 1 за 10 с = 6/мин")
	_check(int(data["enemies_nearby"]) == 3, "enemies_nearby передаётся без изменений")
	_check(_approx(tracker.total_damage, 15.0), "нулевой и отрицательный урон не учитываются")

	tracker.advance(50.0)
	data = tracker.get_features(80.0, 3)
	_check(_approx(float(data["damage_per_minute"]), 15.0), "через 60 с урон считается за полное окно: 15/мин")
	_check(_approx(float(data["kills_per_minute"]), 1.0), "через 60 с убийства считаются за полное окно: 1/мин")
	_check(_approx(float(data["accuracy"]), 0.5), "точность хранится в пределах окна")

	tracker.advance(1.0)
	data = tracker.get_features(80.0, 3)
	_check(_approx(float(data["accuracy"]), 0.0), "выстрелы старше 60 с удалены из окна")
	_check(_approx(float(data["damage_per_minute"]), 15.0), "урон в пределах окна сохраняется")
	_check(tracker.total_shots == 2 and tracker.total_hits == 1 and tracker.total_kills == 1, "общие счётчики сессии не сбрасываются окном")
	_check(_approx(tracker.get_overall_accuracy(), 0.5), "общая точность сессии считается по всем выстрелам")

	tracker.advance(9.1)
	data = tracker.get_features(80.0, 3)
	_check(_approx(float(data["damage_per_minute"]), 0.0), "урон старше 60 с удаляется из окна")
	_check(_approx(float(data["kills_per_minute"]), 0.0), "убийства старше 60 с удаляются из окна")

	tracker.reset()
	_check(tracker.total_shots == 0 and tracker.total_kills == 0 and _approx(tracker.elapsed, 0.0), "reset очищает статистику")


func _test_difficulty_controller() -> void:
	print("\n--- DifficultyController ---")
	var controller: RefCounted = load("res://difficulty_controller.gd").new()
	var params: Dictionary = controller.get_parameters()
	_check(_approx(float(params["intensity"]), 1.0), "начальная интенсивность 1.0")
	_check(_approx(float(params["enemy_speed"]), 120.0), "базовая скорость врага 120")
	_check(_approx(float(params["attack_damage"]), 10.0), "базовый урон атаки 10")
	_check(_approx(float(params["attack_interval"]), 1.0), "базовый интервал атаки 1.0")
	_check(_approx(float(params["spawn_interval"]), 2.6), "базовый интервал появления 2.6")
	_check(int(params["max_enemies"]) == 4, "базовый лимит врагов 4")

	controller.apply_prediction("too_easy")
	params = controller.update(0.2)
	_check(_approx(float(params["target_intensity"]), 1.15), "too_easy повышает цель на 0.15")
	_check(_approx(float(params["intensity"]), 1.05), "интенсивность меняется плавно, а не скачком")
	for _i in range(20):
		controller.apply_prediction("too_easy")
	params = controller.update(10.0)
	_check(_approx(float(params["intensity"]), 1.45), "верхняя граница интенсивности 1.45")
	_check(_approx(float(params["enemy_speed"]), 174.0), "скорость растёт до 174")
	_check(_approx(float(params["attack_damage"]), 14.5), "урон растёт до 14.5")
	_check(_approx(float(params["attack_interval"]), 1.0 / sqrt(1.45)), "интервал атаки сокращается при росте сложности")
	_check(_approx(float(params["spawn_interval"]), 2.6 / 1.45), "спавн ускоряется при росте сложности")
	_check(int(params["max_enemies"]) == 6, "лимит врагов растёт до 6")

	controller.reset()
	for _i in range(20):
		controller.apply_prediction("too_hard")
	params = controller.update(10.0)
	_check(_approx(float(params["intensity"]), 0.65), "нижняя граница интенсивности 0.65")
	_check(_approx(float(params["enemy_speed"]), 78.0), "скорость снижается до 78")
	_check(_approx(float(params["attack_damage"]), 6.5), "урон снижается до 6.5")
	_check(_approx(float(params["attack_interval"]), 1.0 / sqrt(0.65)), "интервал атаки растёт при снижении сложности")
	_check(_approx(float(params["spawn_interval"]), 4.0), "интервал появления растёт до 4 с")
	_check(int(params["max_enemies"]) == 3, "лимит врагов снижается до 3")

	controller.reset()
	controller.apply_prediction("balanced")
	params = controller.update(5.0)
	_check(_approx(float(params["target_intensity"]), 1.0) and _approx(float(params["intensity"]), 1.0), "balanced сохраняет текущую сложность")
	controller.apply_prediction("too_easy")
	controller.apply_prediction("too_easy")
	controller.apply_prediction("balanced")
	params = controller.update(10.0)
	_check(_approx(float(params["target_intensity"]), 1.3), "balanced удерживает достигнутый комфортный уровень")
	_check(_approx(float(params["intensity"]), 1.3), "интенсивность доходит до удерживаемой цели")


func _wait_physics_frames(count: int) -> void:
	for _i in range(count):
		await physics_frame


func _test_gameplay() -> void:
	print("\n--- Игровой процесс ---")
	var scene: PackedScene = load("res://main.tscn")
	var main: Node2D = scene.instantiate()
	root.add_child(main)
	current_scene = main
	await process_frame

	_check(main.session_active, "новая сессия активна")
	_check(main.enemies.size() == 1, "в начале сессии создан один враг")
	_check(_approx(main.player.current_health, 100.0), "здоровье игрока в начале 100")
	_check(not main._overlay.visible, "экран завершения скрыт в начале игры")

	# Изолируем одного врага, чтобы проверить попадание и уничтожение.
	main.spawn_timer = 9999.0
	for extra in main.enemies.slice(1):
		if is_instance_valid(extra):
			extra.queue_free()
	main.enemies.resize(1)
	var enemy: CharacterBody2D = main.enemies[0]
	enemy.set_physics_process(false)
	enemy.global_position = Vector2(180.0, 0.0)
	main.player.global_position = Vector2.ZERO

	main.player.fire(Vector2.RIGHT)
	await _wait_physics_frames(18)
	_check(main.stats.total_shots == 1, "выстрел зарегистрирован")
	_check(main.stats.total_hits == 1, "попадание в врага зарегистрировано")
	_check(_approx(enemy.current_health, 20.0), "враг получил 10 урона, осталось 20 HP")

	main.player.fire(Vector2.RIGHT)
	main.player.fire(Vector2.RIGHT)
	await _wait_physics_frames(36)
	_check(main.stats.total_hits == 3, "все три снаряда попали в цель")
	_check(main.stats.total_kills == 1, "уничтожение врага засчитано")
	_check(not is_instance_valid(enemy), "уничтоженный враг удалён из сцены")
	_check(main.enemies.is_empty(), "список активных врагов очищен")

	main.player.fire(Vector2.LEFT)
	await _wait_physics_frames(16)
	_check(main.stats.total_shots == 4, "промах увеличивает число выстрелов")
	_check(main.stats.total_hits == 3, "промах не увеличивает число попаданий")
	_check(_approx(main.stats.get_overall_accuracy(), 0.75), "точность после трёх попаданий и одного промаха равна 75%")

	main.player.take_damage(25.0)
	_check(_approx(main.player.current_health, 75.0), "игрок получает урон")
	_check(_approx(main.stats.total_damage, 25.0), "полученный урон попадает в статистику")

	main.player.take_damage(1000.0)
	_check(main.player.is_dead, "при нулевом здоровье игрок погибает")
	_check(_approx(main.stats.total_damage, 100.0), "урон ограничен оставшимся здоровьем")
	_check(not main.session_active, "смерть игрока завершает сессию")
	_check(main._overlay.visible, "показан экран завершения игры")

	main.start_session()
	await process_frame
	_check(main.session_active, "перезапуск начинает новую активную сессию")
	_check(not main.player.is_dead and _approx(main.player.current_health, 100.0), "перезапуск восстанавливает игрока")
	_check(main.stats.total_shots == 0 and main.stats.total_kills == 0 and _approx(main.stats.total_damage, 0.0), "перезапуск очищает статистику")
	_check(main.enemies.size() == 1, "после перезапуска создан стартовый враг")
	_check(not main._overlay.visible, "экран завершения скрывается после перезапуска")
	_check(main._prediction_count == 0 and _approx(float(main._last_parameters["intensity"]), 1.0), "перезапуск сбрасывает адаптацию")

	main.queue_free()
	await process_frame
	current_scene = null
