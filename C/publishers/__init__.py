"""Publisher workers. Each one reads a private configuration and pushes."""
__all__ = ["main", "publish"]


def __getattr__(name):
    # Imported lazily so `python3 -m C.publishers.ffmpeg_rtmp` does not import
    # the module twice: once here, and once as __main__.
    if name in __all__:
        from . import ffmpeg_rtmp
        return getattr(ffmpeg_rtmp, name)
    raise AttributeError(name)