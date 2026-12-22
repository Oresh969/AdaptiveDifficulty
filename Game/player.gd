extends CharacterBody2D

## Игрок: движение WASD, стрельба по направлению курсора, здоровье и смерть.

signal shot_fired(projectile: Area2D)
signal damage_taken(amount: float)
signal died

const BULLET_SCENE: PackedScene = preload("res://bullet.tscn")

@export var move_speed: float = 250.0
@export var max_health: float = 100.0
@export var fire_interval: float = 0.18
@export var bullet_speed: float = 800.0
@export var bullet_damage: float = 10.0

var is_dead: bool = false
var current_health: float
var _shoot_cooldown: float = 0.0


func _ready() -> void:
	current_health = max_health


func reset_player() -> void:
	is_dead = false
	current_health = max_health
	velocity = Vector2.ZERO
	_shoot_cooldown = 0.0
	global_position = Vector2.ZERO


func take_damage(amount: float) -> void:
	if is_dead or amount <= 0.0:
		return

	var actual_damage: float = minf(amount, current_health)
	current_health = maxf(current_health - actual_damage, 0.0)
	damage_taken.emit(actual_damage)

	if current_health <= 0.0:
		die()


func die() -> void:
	if is_dead:
		return
	is_dead = true
	velocity = Vector2.ZERO
	died.emit()


func try_shoot() -> bool:
	if is_dead or _shoot_cooldown > 0.0:
		return false

	_shoot_cooldown = fire_interval
	var aim_direction: Vector2 = get_global_mouse_position() - global_position
	if aim_direction.length_squared() < 1.0:
		aim_direction = Vector2.RIGHT
	fire(aim_direction.normalized())
	return true


func fire(direction: Vector2) -> void:
	if is_dead or direction.length_squared() < 0.0001:
		return

	var dir: Vector2 = direction.normalized()
	var projectile: Area2D = BULLET_SCENE.instantiate()
	projectile.direction = dir
	projectile.speed = bullet_speed
	projectile.damage = bullet_damage
	projectile.global_position = global_position + dir * 26.0
	projectile.rotation = dir.angle()

	var scene: Node = get_tree().current_scene
	if scene == null:
		scene = get_parent()
	scene.add_child(projectile)
	shot_fired.emit(projectile)


func _physics_process(delta: float) -> void:
	if is_dead:
		velocity = Vector2.ZERO
		return

	_shoot_cooldown = maxf(_shoot_cooldown - delta, 0.0)

	var direction: Vector2 = Input.get_vector(
		"move_left",
		"move_right",
		"move_up",
		"move_down"
	)
	velocity = direction * move_speed
	move_and_slide()

	if Input.is_mouse_button_pressed(MOUSE_BUTTON_LEFT):
		try_shoot()
