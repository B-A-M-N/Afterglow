"""Concrete media encoders. The program only sees the interface."""
from .ffmpeg import EncoderConfig, FFmpegEncoder

__all__ = ["EncoderConfig", "FFmpegEncoder"]