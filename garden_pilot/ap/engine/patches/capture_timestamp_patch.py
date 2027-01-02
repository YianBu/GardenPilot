"""Compatibility entry for WGC timestamps now provided by the shared adapter."""


def install_capture_timestamp_patch():
    """No hook is needed: WGC already pairs each frame with its QPC timestamp."""
