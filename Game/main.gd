extends Node2D

## Главный узел игры: управляет сессией, спавном, HUD и адаптивным контуром
## «статистика → Python/Random Forest → изменение параметров сложности».

const ENEMY_SCENE: PackedScene = preload("res://enemy.tscn")
const StatsTracker = preload("res://stats_tracker.gd")
const DifficultyController = preload("res://difficulty_controller.gd")
const DifficultyClient = preload("res://difficulty_client.gd")

const SERVICE_URL: String = "http://127.0.0.1:8765"
const PREDICTION_INTERVAL: float = 2.0
const WARMUP_SECONDS: float = 4.0
const NEARBY_RADIUS: float = 300.0
const HEALTH_RETRY_INTERVAL: float = 1.5
const SPAWN_INSET_X: float = 520.0
const SPAWN_INSET_Y: float = 272.0
const MIN_SPAWN_DISTANCE: float = 180.0

const COLOR_TEXT: Color = Color(0.89, 0.93, 0.98, 1.0)
const COLOR_MUTED: Color = Color(0.57, 0.67, 0.8, 1.0)
const COLOR_ACCENT: Color = Color(0.45, 0.82, 1.0, 1.0)
const COLOR_GOOD: Color = Color(0.45, 0.91, 0.66, 1.0)
const COLOR_WARN: Color = Color(1.0, 0.76, 0.4, 1.0)
const COLOR_BAD: Color = Color(1.0, 0.47, 0.51, 1.0)

const CLASS_TITLES: Dictionary = {
	"too_easy": "Too Easy — слишком легко",
	"balanced": "Balanced — сбалансированно",
	"too_hard": "Too Hard — слишком сложно",
}
const CLASS_COLORS: Dictionary = {
	"too_easy": Color(0.43, 0.92, 0.75, 1.0),
	"balanced": Color(1.0, 0.82, 0.43, 1.0),
	"too_hard": Color(1.0, 0.48, 0.52, 1.0),
}

@onready var player: CharacterBody2D = $Player

var stats: RefCounted = StatsTracker.new()
var difficulty: RefCounted = DifficultyController.new()
var client: Node
var enemies: Array = []
var projectiles: Array = []
var session_active: bool = false
var session_time: float = 0.0
var spawn_timer: float = 0.0

var _session_token: int = 0
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()
var _last_parameters: Dictionary = {}
var _service_online: bool = false
var _last_error: String = ""
var _last_prediction: Dictionary = {}
var _last_prediction_time: float = -1.0
var _last_sent_features: Dictionary = {}
var _next_prediction_time: float = WARMUP_SECONDS
var _next_health_check: float = 0.0
var _prediction_count: int = 0

# Ссылки на элементы HUD, создаваемые в _build_ui().
var _health_label: Label
var _health_bar: ProgressBar
var _health_fill: StyleBoxFlat
var _stats_label: Label
var _status_label: Label
var _class_label: Label
var _confidence_label: Label
var _intensity_label: Label
var _params_label: Label
var _overlay: ColorRect
var _game_over_stats: Label


func _ready() -> void:
	_rng.randomize()
	_build_ui()

	client = DifficultyClient.new()
	client.name = "DifficultyClient"
	client.configure(SERVICE_URL)
	add_child(client)
	client.health_received.connect(_on_health_received)
	client.prediction_received.connect(_on_prediction_received)
	client.request_failed.connect(_on_request_failed)

	player.shot_fired.connect(_on_player_shot_fired)
	player.damage_taken.connect(_on_player_damage_taken)
	player.died.connect(_on_player_died)

	_last_parameters = difficulty.get_parameters()
	start_session()


func start_session() -> void:
	_clear_world()
	_session_token += 1
	session_time = 0.0
	spawn_timer = 0.0
	session_active = true

	stats.reset()
	difficulty.reset()
	_last_parameters = difficulty.get_parameters()
	_last_prediction = {}
	_last_prediction_time = -1.0
	_last_sent_features = {}
	_prediction_count = 0
	_service_online = false
	_last_error = ""
	_next_prediction_time = WARMUP_SECONDS
	_next_health_check = 0.0

	player.reset_player()
	_overlay.visible = false
	_spawn_enemy()
	spawn_timer = float(_last_parameters["spawn_interval"])
	_update_hud()


func _process(delta: float) -> void:
	if not session_active:
		return

	stats.advance(delta)
	session_time += delta
	_last_parameters = difficulty.update(delta)
	_apply_difficulty_to_enemies()

	spawn_timer -= delta
	if spawn_timer <= 0.0 and enemies.size() < int(_last_parameters["max_enemies"]):
		if _spawn_enemy():
			spawn_timer = float(_last_parameters["spawn_interval"])

	_process_model_client()
	_update_hud()


func _input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_R:
			start_session()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_ESCAPE:
			get_tree().quit()


# ---------------------------------------------------------------------------
# Игровой мир и события
# ---------------------------------------------------------------------------

func _clear_world() -> void:
	for projectile in projectiles:
		if is_instance_valid(projectile):
			projectile.queue_free()
	projectiles.clear()

	for enemy in enemies:
		if is_instance_valid(enemy):
			enemy.queue_free()
	enemies.clear()


func _spawn_enemy() -> bool:
	var limit: int = int(_last_parameters.get("max_enemies", 4))
	if enemies.size() >= limit:
		return false

	var enemy: CharacterBody2D = ENEMY_SCENE.instantiate()
	enemy.position = _pick_spawn_position()
	add_child(enemy)
	enemies.append(enemy)
	enemy.died.connect(_on_enemy_died)
	enemy.apply_difficulty(_last_parameters)
	return true


func _pick_spawn_position() -> Vector2:
	var chosen: Vector2 = Vector2(SPAWN_INSET_X, 0.0)
	for _attempt in range(24):
		var side: int = _rng.randi_range(0, 3)
		match side:
			0:
				chosen = Vector2(-SPAWN_INSET_X, _rng.randf_range(-SPAWN_INSET_Y, SPAWN_INSET_Y))
			1:
				chosen = Vector2(SPAWN_INSET_X, _rng.randf_range(-SPAWN_INSET_Y, SPAWN_INSET_Y))
			2:
				chosen = Vector2(_rng.randf_range(-SPAWN_INSET_X, SPAWN_INSET_X), -SPAWN_INSET_Y)
			_:
				chosen = Vector2(_rng.randf_range(-SPAWN_INSET_X, SPAWN_INSET_X), SPAWN_INSET_Y)
		if chosen.distance_to(player.global_position) >= MIN_SPAWN_DISTANCE:
			return chosen
	return chosen


func _apply_difficulty_to_enemies() -> void:
	for enemy in enemies:
		if is_instance_valid(enemy):
			enemy.apply_difficulty(_last_parameters)


func _on_enemy_died(enemy: Node) -> void:
	enemies.erase(enemy)
	if session_active:
		stats.register_kill()


func _on_player_shot_fired(projectile: Area2D) -> void:
	projectiles.append(projectile)
	projectile.hit_enemy.connect(_on_bullet_hit_enemy)
	projectile.tree_exited.connect(_on_projectile_exited.bind(projectile))
	if session_active:
		stats.register_shot()


func _on_bullet_hit_enemy() -> void:
	if session_active:
		stats.register_hit()


func _on_projectile_exited(projectile: Area2D) -> void:
	projectiles.erase(projectile)


func _on_player_damage_taken(amount: float) -> void:
	if session_active:
		stats.register_damage(amount)


func _on_player_died() -> void:
	if not session_active:
		return
	session_active = false

	for enemy in enemies:
		if is_instance_valid(enemy):
			enemy.set_physics_process(false)
			enemy.velocity = Vector2.ZERO
	_show_game_over()
	_update_hud()


func _health_percent() -> float:
	return clampf(player.current_health / player.max_health * 100.0, 0.0, 100.0)


func _count_enemies_nearby() -> int:
	var count: int = 0
	for enemy in enemies:
		if is_instance_valid(enemy) and not enemy.is_dead:
			if enemy.global_position.distance_to(player.global_position) <= NEARBY_RADIUS:
				count += 1
	return count


# ---------------------------------------------------------------------------
# Обмен с Python-сервисом и адаптация
# ---------------------------------------------------------------------------

func _process_model_client() -> void:
	if client == null or client.is_busy():
		return

	if not _service_online:
		if session_time >= _next_health_check:
			_next_health_check = session_time + HEALTH_RETRY_INTERVAL
			client.check_health(_session_token)
		return

	if session_time < WARMUP_SECONDS or session_time < _next_prediction_time:
		return

	var features: Dictionary = stats.get_features(_health_percent(), _count_enemies_nearby())
	if client.predict(features, _session_token):
		_last_sent_features = features
		_next_prediction_time = session_time + PREDICTION_INTERVAL


func _on_health_received(token: int) -> void:
	if token != _session_token:
		return
	_service_online = true
	_last_error = ""


func _on_prediction_received(prediction: Dictionary, token: int) -> void:
	if token != _session_token or not session_active:
		return
	_service_online = true
	_last_error = ""

	var label: String = str(prediction.get("label", ""))
	if not CLASS_TITLES.has(label):
		_last_error = "неизвестный класс: " + label
		return

	_last_prediction = prediction
	_last_prediction_time = session_time
	_prediction_count += 1
	_last_parameters = difficulty.apply_prediction(label)
	_apply_difficulty_to_enemies()
	print(
		"[ML] t=%.1f label=%s confidence=%.3f target_intensity=%.2f" % [
			session_time,
			label,
			float(prediction.get("confidence", 0.0)),
			float(_last_parameters["target_intensity"]),
		]
	)


func _on_request_failed(kind: int, message: String, token: int) -> void:
	if token != _session_token:
		return
	_service_online = false
	_last_error = message
	if kind == DifficultyClient.RequestKind.HEALTH:
		_next_health_check = session_time + HEALTH_RETRY_INTERVAL
	else:
		_next_health_check = session_time + 0.8
		_next_prediction_time = maxf(_next_prediction_time, session_time + 1.5)


# ---------------------------------------------------------------------------
# HUD
# ---------------------------------------------------------------------------

func _build_ui() -> void:
	var layer: CanvasLayer = CanvasLayer.new()
	layer.name = "HUD"
	layer.layer = 10
	add_child(layer)

	# Левая панель — состояние игрока.
	var left_panel: Panel = _make_panel(Vector2(18, 16), Vector2(430, 176))
	layer.add_child(left_panel)
	left_panel.add_child(_make_label("СОСТОЯНИЕ ИГРОКА", Vector2(18, 12), 14, COLOR_MUTED))
	_health_label = _make_label("Здоровье: 100 / 100", Vector2(18, 34), 22, COLOR_TEXT)
	left_panel.add_child(_health_label)

	_health_bar = ProgressBar.new()
	_health_bar.position = Vector2(18, 70)
	_health_bar.size = Vector2(394, 12)
	_health_bar.max_value = 100.0
	_health_bar.value = 100.0
	_health_bar.show_percentage = false
	_health_bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var bar_bg: StyleBoxFlat = StyleBoxFlat.new()
	bar_bg.bg_color = Color(0.13, 0.17, 0.23, 1.0)
	bar_bg.set_corner_radius_all(6)
	_health_fill = StyleBoxFlat.new()
	_health_fill.bg_color = COLOR_GOOD
	_health_fill.set_corner_radius_all(6)
	_health_bar.add_theme_stylebox_override("background", bar_bg)
	_health_bar.add_theme_stylebox_override("fill", _health_fill)
	left_panel.add_child(_health_bar)

	_stats_label = _make_label("", Vector2(18, 96), 15, COLOR_TEXT)
	left_panel.add_child(_stats_label)

	# Правая панель — вывод модели и параметры адаптации.
	var right_panel: Panel = _make_panel(
		Vector2(704, 16),
		Vector2(430, 236),
		Color(0.29, 0.58, 0.8, 0.65)
	)
	layer.add_child(right_panel)
	right_panel.add_child(_make_label("АДАПТИВНАЯ СЛОЖНОСТЬ", Vector2(18, 12), 14, COLOR_ACCENT))
	_status_label = _make_label("ML-сервис: подключение...", Vector2(18, 35), 15, COLOR_WARN)
	right_panel.add_child(_status_label)
	_class_label = _make_label("Решение модели: —", Vector2(18, 61), 23, COLOR_TEXT)
	right_panel.add_child(_class_label)
	_confidence_label = _make_label("Уверенность модели: —", Vector2(18, 97), 15, COLOR_MUTED)
	right_panel.add_child(_confidence_label)
	_intensity_label = _make_label("Интенсивность: 1.00  →  цель 1.00", Vector2(18, 123), 17, COLOR_TEXT)
	right_panel.add_child(_intensity_label)
	_params_label = _make_label("", Vector2(18, 156), 15, COLOR_TEXT)
	right_panel.add_child(_params_label)

	# Подсказка по управлению.
	var hint: Label = _make_label(
		"WASD — движение     ЛКМ — стрельба     R — начать заново     Esc — выход",
		Vector2(80, 609),
		16,
		Color(0.68, 0.76, 0.87, 1.0)
	)
	hint.size = Vector2(992, 28)
	hint.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	layer.add_child(hint)

	# Экран завершения сессии.
	_overlay = ColorRect.new()
	_overlay.name = "GameOverOverlay"
	_overlay.position = Vector2.ZERO
	_overlay.size = Vector2(1152, 648)
	_overlay.color = Color(0.02, 0.03, 0.06, 0.84)
	_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	layer.add_child(_overlay)

	var over_title: Label = _make_label("ИГРА ОКОНЧЕНА", Vector2(0, 132), 54, COLOR_BAD)
	over_title.size = Vector2(1152, 72)
	over_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_overlay.add_child(over_title)

	var over_subtitle: Label = _make_label("Игровая сессия завершена", Vector2(0, 212), 20, COLOR_MUTED)
	over_subtitle.size = Vector2(1152, 34)
	over_subtitle.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_overlay.add_child(over_subtitle)

	_game_over_stats = _make_label("", Vector2(176, 286), 22, COLOR_TEXT)
	_game_over_stats.size = Vector2(800, 180)
	_game_over_stats.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_overlay.add_child(_game_over_stats)

	var over_hint: Label = _make_label("Нажмите R, чтобы начать новую сессию", Vector2(0, 516), 24, COLOR_WARN)
	over_hint.size = Vector2(1152, 40)
	over_hint.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_overlay.add_child(over_hint)
	_overlay.visible = false


func _make_panel(pos: Vector2, panel_size: Vector2, border_color: Color = Color(0.27, 0.4, 0.58, 0.65)) -> Panel:
	var panel: Panel = Panel.new()
	panel.position = pos
	panel.size = panel_size
	panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = Color(0.045, 0.063, 0.1, 0.93)
	style.border_color = border_color
	style.set_border_width_all(1)
	style.set_corner_radius_all(12)
	style.shadow_color = Color(0.0, 0.0, 0.0, 0.28)
	style.shadow_size = 8
	panel.add_theme_stylebox_override("panel", style)
	return panel


func _make_label(text: String, pos: Vector2, font_size: int, color: Color) -> Label:
	var label: Label = Label.new()
	label.text = text
	label.position = pos
	label.add_theme_font_size_override("font_size", font_size)
	label.add_theme_color_override("font_color", color)
	label.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return label


func _update_hud() -> void:
	var health_pct: float = _health_percent()
	_health_label.text = "Здоровье: %.0f / %.0f" % [player.current_health, player.max_health]
	_health_bar.value = health_pct
	if health_pct >= 60.0:
		_health_fill.bg_color = COLOR_GOOD
	elif health_pct >= 30.0:
		_health_fill.bg_color = COLOR_WARN
	else:
		_health_fill.bg_color = COLOR_BAD

	var features: Dictionary = stats.get_features(health_pct, _count_enemies_nearby())
	_stats_label.text = (
		"Урон/мин: %.1f     Убийств/мин: %.1f\n"
		+ "Убийств: %d     Точность: %.0f%%     Рядом: %d"
	) % [
		float(features["damage_per_minute"]),
		float(features["kills_per_minute"]),
		stats.total_kills,
		float(features["accuracy"]) * 100.0,
		int(features["enemies_nearby"]),
	]

	if _service_online:
		_status_label.text = "ML-сервис: онлайн"
		_status_label.add_theme_color_override("font_color", COLOR_GOOD)
	else:
		_status_label.text = "ML-сервис: ожидание (запустите start_service.bat)"
		_status_label.add_theme_color_override("font_color", COLOR_WARN)

	if _last_prediction.is_empty():
		_class_label.text = "Решение модели: —"
		_class_label.add_theme_color_override("font_color", COLOR_MUTED)
		_confidence_label.text = "Уверенность модели: —"
	else:
		var label: String = str(_last_prediction.get("label", "balanced"))
		_class_label.text = str(CLASS_TITLES.get(label, label))
		_class_label.add_theme_color_override("font_color", CLASS_COLORS.get(label, COLOR_TEXT))
		_confidence_label.text = "Уверенность модели: %.0f%%   (t = %.1f с)" % [
			float(_last_prediction.get("confidence", 0.0)) * 100.0,
			_last_prediction_time,
		]

	var current: float = float(_last_parameters["intensity"])
	var target: float = float(_last_parameters["target_intensity"])
	_intensity_label.text = "Интенсивность: %.2f  →  цель %.2f" % [current, target]
	_params_label.text = (
		"Скорость врагов: %.0f px/с\n"
		+ "Урон атаки: %.1f     Интервал атаки: %.2f с\n"
		+ "Появление врага: %.2f с     Лимит: %d"
	) % [
		float(_last_parameters["enemy_speed"]),
		float(_last_parameters["attack_damage"]),
		float(_last_parameters["attack_interval"]),
		float(_last_parameters["spawn_interval"]),
		int(_last_parameters["max_enemies"]),
	]


func _show_game_over() -> void:
	_game_over_stats.text = (
		"Вы продержались: %.1f с\n"
		+ "Уничтожено врагов: %d     Выстрелов: %d     Попаданий: %d\n"
		+ "Точность: %.0f%%     Получено урона: %.0f\n"
		+ "Итоговая интенсивность: %.2f     Решений модели: %d"
	) % [
		session_time,
		stats.total_kills,
		stats.total_shots,
		stats.total_hits,
		stats.get_overall_accuracy() * 100.0,
		stats.total_damage,
		float(_last_parameters["intensity"]),
		_prediction_count,
	]
	_overlay.visible = true
