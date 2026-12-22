extends CharacterBody2D

## Противник: преследует игрока, поддерживает дистанцию и периодически атакует.
## Скорость, урон и интервал атаки задаются контроллером сложности.

signal died(enemy: Node)

@export var move_speed: float = 120.0
@export var stopping_distance: float = 64.0
@export var retreat_distance: float = 42.0
@export var attack_damage: float = 10.0
@export var attack_interval: float = 1.0
@export var max_health: float = 30.0

var current_health: float
var attack_cooldown: float = 0.0
var player: Node2D
var is_dead: bool = false


func _ready() -> void:
	add_to_group("enemies")
	current_health = max_health
	player = get_tree().get_first_node_in_group("player") as Node2D
	queue_redraw()


func apply_difficulty(parameters: Dictionary) -> void:
	if is_dead:
		return
	move_speed = float(parameters.get("enemy_speed", move_speed))
	attack_damage = float(parameters.get("attack_damage", attack_damage))
	attack_interval = float(parameters.get("attack_interval", attack_interval))


func take_damage(amount: float) -> void:
	if is_dead or amount <= 0.0:
		return
	current_health = maxf(current_health - amount, 0.0)
	queue_redraw()
	if current_health <= 0.0:
		die()


func _draw() -> void:
	if is_dead or current_health >= max_health:
		return
	var ratio: float = clampf(current_health / max_health, 0.0, 1.0)
	draw_rect(Rect2(-19.0, -31.0, 38.0, 5.0), Color(0.08, 0.1, 0.15, 0.9), true)
	draw_rect(Rect2(-18.0, -30.0, 36.0 * ratio, 3.0), Color(1.0, 0.48, 0.4, 1.0), true)


func die() -> void:
	if is_dead:
		return
	is_dead = true
	velocity = Vector2.ZERO
	died.emit(self)
	queue_free()


func _physics_process(delta: float) -> void:
	if is_dead:
		return
	if not is_instance_valid(player):
		velocity = Vector2.ZERO
		return
	if player.get("is_dead") == true:
		velocity = Vector2.ZERO
		return

	var offset: Vector2 = player.global_position - global_position
	var distance: float = offset.length()

	if distance > stopping_distance:
		velocity = offset.normalized() * move_speed
	elif distance < retreat_distance and distance > 0.001:
		velocity = -offset.normalized() * move_speed
	else:
		velocity = Vector2.ZERO

	move_and_slide()
	try_attack(delta)


func try_attack(delta: float) -> void:
	attack_cooldown = maxf(attack_cooldown - delta, 0.0)

	if not is_instance_valid(player) or is_dead:
		return

	var distance: float = global_position.distance_to(player.global_position)
	if distance <= stopping_distance and attack_cooldown <= 0.0:
		if player.has_method("take_damage"):
			player.take_damage(attack_damage)
			attack_cooldown = attack_interval
