extends SceneTree

## Автоматический визуальный прогон для скриншотов в пояснительную записку.
## Запускается в оконном режиме (не headless), требует запущенный start_service.bat:
##   Godot --path Game --script res://tests/capture_runner.gd

var _main: Node2D
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()
var _shutdown_requested: bool = false
var _screenshots_dir: String = ""


func _initialize() -> void:
	call_deferred("_run")


func _wait_until(predicate: Callable, max_frames: int = 900) -> bool:
	for _i in range(max_frames):
		if predicate.call():
			return true
		await process_frame
	return predicate.call()


func _save_screenshot(file_name: String) -> void:
	await process_frame
	await RenderingServer.frame_post_draw
	var image: Image = root.get_texture().get_image()
	var path: String = _screenshots_dir.path_join(file_name)
	var error: Error = image.save_png(path)
	print("[CAPTURE] %s -> %s (%dx%d)" % [file_name, "OK" if error == OK else str(error), image.get_width(), image.get_height()])
	await process_frame


func _shoot_nearest() -> void:
	var target: Node2D = null
	var best: float = INF
	for enemy in _main.enemies:
		if is_instance_valid(enemy) and not enemy.is_dead:
			var d: float = enemy.global_position.distance_squared_to(_main.player.global_position)
			if d < best:
				best = d
				target = enemy
	if target == null:
		return
	var direction: Vector2 = target.global_position - _main.player.global_position
	if direction.length_squared() < 0.001:
		return
	_main.player.fire(direction.normalized().rotated(_rng.randf_range(-0.012, 0.012)))


func _run() -> void:
	_rng.seed = 20261222
	_screenshots_dir = ProjectSettings.globalize_path("res://").path_join("../docs/screenshots").simplify_path()
	DirAccess.make_dir_recursive_absolute(_screenshots_dir)

	_main = load("res://main.tscn").instantiate()
	root.add_child(_main)
	current_scene = _main
	await process_frame
	# Одинаковая последовательность спавна делает демонстрационные снимки воспроизводимыми.
	_main._rng.seed = 20261222
	_main.start_session()
	await process_frame

	var online: bool = await _wait_until(func() -> bool: return _main._service_online, 360)
	if not online:
		print("[CAPTURE] ML-сервис недоступен — сначала запустите start_service.bat")
		quit(1)
		return
	print("[CAPTURE] сервис онлайн, начинаем визуальный прогон")

	# Часть 1. Сильный бот: демонстрируем рост сложности и активный бой.
	_bot_cooldown = 0.0
	var _last_t: float = _main.session_time
	var initial_saved: bool = false
	var easy_saved: bool = false
	var gathering: bool = false
	while _main.session_active and _main.session_time < 30.0:
		await process_frame
		var delta: float = maxf(_main.session_time - _last_t, 0.0)
		_last_t = _main.session_time
		if not gathering and float(_main._last_parameters["intensity"]) >= 1.44 and _main._prediction_count >= 3:
			# Даём нескольким врагам появиться в кадре, чтобы снимок показывал активный бой.
			gathering = true
		if delta > 0.0 and not gathering:
			_bot_cooldown -= delta
			if _bot_cooldown <= 0.0:
				_shoot_nearest()
				_bot_cooldown = 0.18
		if not initial_saved and _main.session_time >= 2.0 and not _main.projectiles.is_empty() and _main.enemies.size() == 1:
			initial_saved = true
			await _save_screenshot("01_gameplay.png")
		if gathering and _main.enemies.size() >= 2:
			_shoot_nearest()
			await process_frame
			_shoot_nearest()
			easy_saved = true
			await _save_screenshot("02_adaptation_too_easy.png")
			break
	print("[CAPTURE] сильный бот: время=%.1f убито=%d здоровье=%.0f решений=%d интенсивность=%.2f" % [
		_main.session_time, _main.stats.total_kills, _main.player.current_health,
		_main._prediction_count, float(_main._last_parameters["intensity"])
	])

	# Часть 2. Пассивный игрок: демонстрируем снижение сложности и экран завершения.
	_main.start_session()
	await process_frame
	var hard_saved: bool = false
	while _main.session_active and _main.session_time < 40.0:
		await process_frame
		if not hard_saved and _main._prediction_count >= 1 and str(_main._last_prediction.get("label", "")) == "too_hard":
			hard_saved = true
			await _save_screenshot("03_adaptation_too_hard.png")
		if not _main.session_active:
			break
	# Даём кадру с экраном GAME OVER отрисоваться.
	await process_frame
	await process_frame
	await _save_screenshot("04_game_over.png")
	print("[CAPTURE] пассивный игрок: время=%.1f здоровье=%.0f решений=%d интенсивность=%.2f активна=%s" % [
		_main.session_time, _main.player.current_health, _main._prediction_count,
		float(_main._last_parameters["intensity"]), str(_main.session_active)
	])

	_main.queue_free()
	await process_frame
	current_scene = null
	quit(0)


var _bot_cooldown: float = 0.0
