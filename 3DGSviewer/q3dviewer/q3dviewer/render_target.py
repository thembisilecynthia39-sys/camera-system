"""Sized OpenGL framebuffer targets used by stills and final video frames."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, GL_DRAW_FRAMEBUFFER,
    GL_FRAMEBUFFER, GL_NEAREST, GL_READ_FRAMEBUFFER, GL_RGBA, GL_RGBA16F,
    GL_UNSIGNED_BYTE, glBindFramebuffer, glBlitFramebuffer, glReadPixels,
)
try:
    from q3dviewer.Qt.QtGui import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
except ImportError:  # Native Qt 6 moved these classes out of QtGui.
    from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat


class RenderTargetError(ValueError):
    """Raised when a requested render target cannot be allocated safely."""


class RenderTarget:
    """Own one color/depth framebuffer while the q3dviewer context is current."""

    def __init__(self, width, height, max_dimension=8192, *, floating_color=False):
        self.width, self.height = self.validate_size(width, height, max_dimension)
        fmt = QOpenGLFramebufferObjectFormat()
        fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)
        if floating_color:
            fmt.setInternalTextureFormat(GL_RGBA16F)
        self.fbo = QOpenGLFramebufferObject(self.width, self.height, fmt)
        if not self.fbo.isValid():
            self.fbo = None
            raise RenderTargetError("OpenGL render target allocation failed")

    @staticmethod
    def validate_size(width, height, max_dimension=8192):
        try:
            width = int(width)
            height = int(height)
            max_dimension = int(max_dimension)
        except (TypeError, ValueError):
            raise RenderTargetError("render target dimensions must be integers")
        if width <= 0 or height <= 0:
            raise RenderTargetError("render target dimensions must be positive")
        if max_dimension <= 0 or width > max_dimension or height > max_dimension:
            raise RenderTargetError("render target dimensions exceed the safety limit")
        return width, height

    def bind(self):
        if self.fbo is None or not self.fbo.bind():
            raise RenderTargetError("OpenGL render target could not be bound")

    def release(self):
        if self.fbo is not None:
            self.fbo.release()

    def blit_to(self, framebuffer):
        """Present accumulated color and preserve depth in the widget FBO."""
        if self.fbo is None:
            raise RenderTargetError("render target has already been released")
        try:
            glBindFramebuffer(GL_READ_FRAMEBUFFER, self.fbo.handle())
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, int(framebuffer))
            glBlitFramebuffer(
                0, 0, self.width, self.height,
                0, 0, self.width, self.height,
                GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT, GL_NEAREST,
            )
        finally:
            glBindFramebuffer(GL_FRAMEBUFFER, int(framebuffer))

    def read_rgba(self):
        if self.fbo is None:
            raise RenderTargetError("render target has already been released")
        pixels = glReadPixels(0, 0, self.width, self.height, GL_RGBA, GL_UNSIGNED_BYTE)
        frame = np.frombuffer(bytes(pixels), dtype=np.uint8)
        expected = self.width * self.height * 4
        if frame.size < expected:
            raise RenderTargetError("OpenGL render target readback returned incomplete pixels")
        return np.flip(frame[:expected].reshape(self.height, self.width, 4), 0).copy()


__all__ = ["RenderTarget", "RenderTargetError"]
