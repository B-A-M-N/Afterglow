"""Supported relay adapters. Each one is a shape, never a destination."""
from . import generic_rtmp, mediamtx

__all__ = ["generic_rtmp", "mediamtx"]