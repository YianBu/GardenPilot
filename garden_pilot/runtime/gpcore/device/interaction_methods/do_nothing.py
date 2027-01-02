"""Read-only mode: capture is allowed, input is not sent."""
from garden_pilot.runtime.engine.interaction_base import BaseInteraction


class DoNothingInteraction(BaseInteraction):
    """Keep the base class's no-op input methods for replay and visual checks."""
