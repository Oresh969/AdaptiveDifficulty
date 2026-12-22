extends Area2D

## Снаряд игрока: летит по прямой, наносит урон первому встреченному врагу
## и исчезает при попадании, столкновении со стеной или по истечении времени жизни.

signal hit_enemy

@export var speed: float = 800.0
@export var damage: float = 10.0
@export var lifetime: float = 1.6

var direction: Vector2 = Vector2.RIGHT
var _spent: bool = false


func _ready() -> void:
	body_entered.connect(_on_body_entered)
	rotation = direction.angle()


func _physics_process(delta: float) -> void:
	if _spent:
		return
	global_position += direction * speed * delta
	lifetime -= delta
	if lifetime <= 0.0:
		_spent = true
		queue_free()


func _on_body_entered(body: Node) -> void:
	if _spent or body == null:
		return

	if body.is_in_group("enemies"):
		_spent = true
		hit_enemy.emit()
		if body.has_method("take_damage"):
			body.take_damage(damage)
		queue_free()
	elif body is StaticBody2D:
		# Стены и прочие статические препятствия гасят снаряд.
		_spent = true
		queue_free()
	# Игрок и другие снаряды игнорируются.
