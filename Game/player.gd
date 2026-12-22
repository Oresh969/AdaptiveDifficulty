extends CharacterBody2D

@export var move_speed: float = 250.0
@export var max_health: float = 100.0
var is_dead: bool = false

var current_health: float


func _ready() -> void:
    current_health = max_health


func take_damage(amount: float) -> void:
    if is_dead:
        return

    current_health = maxf(current_health - amount, 0.0)

    print("Player health: ", current_health)

    if current_health <= 0.0:
        die()


func die() -> void:
    is_dead = true
    velocity = Vector2.ZERO

    print("GAME OVER")


func _physics_process(_delta: float) -> void:
    if is_dead:
        velocity = Vector2.ZERO
        return

    var direction := Input.get_vector(
        "move_left",
        "move_right",
        "move_up",
        "move_down"
    )

    velocity = direction * move_speed
    move_and_slide()
