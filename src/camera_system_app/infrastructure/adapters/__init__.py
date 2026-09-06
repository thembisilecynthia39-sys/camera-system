"""Runtime adapters for existing subsystem implementations.

The capture adapter is intentionally lazy.  The Windows Qt shell can render
the application and result-view pages without importing the Jetson camera
stack or its ``multiwebcam/src`` compatibility modules.
"""

__all__ = ["MultiWebcamCaptureAdapter"]


def __getattr__(name: str):
    if name != "MultiWebcamCaptureAdapter":
        raise AttributeError(
            "module {!r} has no attribute {!r}".format(__name__, name)
        )

    from camera_system_app.infrastructure.adapters.multiwebcam_capture import (
        MultiWebcamCaptureAdapter,
    )

    globals()[name] = MultiWebcamCaptureAdapter
    return MultiWebcamCaptureAdapter
