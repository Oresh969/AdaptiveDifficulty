extends ColorRect

## Статичный фон арены: координатная сетка и мягкие концентрические ориентиры.

func _ready() -> void:
	queue_redraw()


func _draw() -> void:
	var w: float = size.x
	var h: float = size.y
	var center: Vector2 = Vector2(w * 0.5, h * 0.5)

	# Лёгкое центральное свечение, составленное из полупрозрачных кругов.
	for radius in range(330, 50, -28):
		var strength: float = 0.006 + float(330 - radius) / 280.0 * 0.006
		draw_circle(center, float(radius), Color(0.3, 0.56, 0.86, strength), true)

	var grid_color: Color = Color(0.21, 0.34, 0.52, 0.23)
	for x in range(0, int(w) + 1, 64):
		draw_line(Vector2(float(x), 0.0), Vector2(float(x), h), grid_color, 1.0)
	for y in range(0, int(h) + 1, 64):
		draw_line(Vector2(0.0, float(y)), Vector2(w, float(y)), grid_color, 1.0)

	draw_arc(center, 300.0, 0.0, TAU, 96, Color(0.35, 0.63, 0.9, 0.16), 1.5, true)
	draw_arc(center, 180.0, 0.0, TAU, 72, Color(0.35, 0.63, 0.9, 0.12), 1.5, true)

	# Небольшие маркеры по углам игровой зоны.
	var corner_color: Color = Color(0.32, 0.62, 0.88, 0.42)
	var points: Array[Vector2] = [
		Vector2(34.0, 34.0), Vector2(w - 34.0, 34.0),
		Vector2(34.0, h - 34.0), Vector2(w - 34.0, h - 34.0),
	]
	for point in points:
		draw_circle(point, 3.0, corner_color, true)
