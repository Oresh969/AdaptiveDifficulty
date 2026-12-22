extends CharacterBody2D

@export var move_speed: float = 120.0
@export var stopping_distance: float = 64.0
@export var retreat_distance: float = 42.0
@export var attack_damage: float = 10.0
@export var attack_interval: float = 1.0
var attack_cooldown: float = 0.0

var player: Node2D


func _ready() -> void:
    player = get_tree().get_first_node_in_group("player") as Node2D


func _physics_process(delta: float) -> void:
    if not is_instance_valid(player):
        velocity = Vector2.ZERO
        return

    var offset: Vector2 = player.global_position - global_position
    var distance: float = offset.length()

    if distance > stopping_distance:
        # Противник слишком далеко — приближается
        velocity = offset.normalized() * move_speed

    elif distance < retreat_distance:
        # Противник слишком близко — отступает
        velocity = -offset.normalized() * move_speed

    else:
        # Дистанция подходящая — стоит на месте
        velocity = Vector2.ZERO
        

    move_and_slide()
    try_attack(delta)

func try_attack(delta: float) -> void:
    attack_cooldown = maxf(attack_cooldown - delta, 0.0)

    if not is_instance_valid(player):
        return

    var distance: float = global_position.distance_to(
        player.global_position
    )

    if distance <= stopping_distance and attack_cooldown <= 0.0:
        if player.has_method("take_damage"):
            player.take_damage(attack_damage)
            attack_cooldown = attack_interval
