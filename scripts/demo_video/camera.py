""" The clock of the demo video, which the app's timers run on, and its camera. """
# Imports
import math
from dataclasses import dataclass
from typing import ClassVar, override

import numpy as np
from PySide6.QtCore import QPointF, QTimer
from PySide6.QtGui import QTransform
from scenery import HEIGHT, WIDTH

# Constants
SPRING: float = 7.0
""" Stiffness of the camera, in radians per second: it settles on a new shot in under a second, without overshooting it. """


# Classes
class Clock:
	""" The time of the video, which the overlay, the listener and the timers read instead of the real one. """
	seconds: float = 0.0


class ClockTimer(QTimer):
	""" A single-shot `QTimer` that times out on the video's clock, when `ClockTimer.ring` passes its deadline. """
	deadlines: ClassVar[dict[ClockTimer, float]] = {}

	@override
	def start(self, msec: int | None = None) -> None:
		ClockTimer.deadlines[self] = Clock.seconds + (self.interval() if msec is None else msec) / 1000

	@override
	def stop(self) -> None:
		ClockTimer.deadlines.pop(self, None)

	@staticmethod
	def ring() -> None:
		for timer, deadline in sorted(ClockTimer.deadlines.items(), key=lambda item: item[1]):
			if deadline <= Clock.seconds and ClockTimer.deadlines.get(timer) == deadline:
				del ClockTimer.deadlines[timer]
				timer.timeout.emit()


@dataclass(frozen=True)
class Shot:
	center: QPointF
	zoom: float
	spring: float = SPRING
	""" How stiffly the camera is pulled to the shot, in radians per second. """


class Camera:
	""" A spring pulling the view toward a shot, on its center and on the logarithm of its zoom. """

	def __init__(self) -> None:
		self.position = np.array([WIDTH / 2, HEIGHT / 2, 0.0])
		self.velocity = np.zeros(3)

	def follow(self, shot: Shot, seconds: float) -> None:
		target = np.array([shot.center.x(), shot.center.y(), math.log(shot.zoom)])
		self.velocity += (shot.spring**2 * (target - self.position) - 2 * shot.spring * self.velocity) * seconds
		self.position += self.velocity * seconds

	def zoom(self) -> float:
		return math.exp(self.position[2])

	def transform(self) -> QTransform:
		""" From the desktop to the video, the view kept inside the desktop. """
		zoom = self.zoom()
		half_width, half_height = WIDTH / zoom / 2, HEIGHT / zoom / 2
		x = min(max(float(self.position[0]), half_width), WIDTH - half_width)
		y = min(max(float(self.position[1]), half_height), HEIGHT - half_height)
		return QTransform().translate(WIDTH / 2, HEIGHT / 2).scale(zoom, zoom).translate(-x, -y)

