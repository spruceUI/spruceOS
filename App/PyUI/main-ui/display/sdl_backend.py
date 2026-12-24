"""Select one SDL implementation for the UI process, keeping window/renderer APIs shared."""

import os


class SdlBackend:
    _backend = None
    _backend_name = None

    @classmethod
    def _get_backend(cls):
        if cls._backend is None:
            name = os.environ.get('PYUI_SDL_BACKEND')
            if not name:
                from devices.device import Device
                device = Device.get_device()
                if device is None:
                    raise RuntimeError('Initialize a device before selecting the SDL backend')
                name = device.get_sdl_backend()
            if name == 'direct':
                from display.sdl_backend_direct import SdlBackendDirect as implementation
            elif name == 'ext':
                from display.sdl_backend_ext import SdlBackendExt as implementation
            else:
                raise ValueError('Unknown SDL backend %r; expected direct or ext' % name)
            cls._backend, cls._backend_name = implementation, name
        return cls._backend

    @classmethod
    def get_backend_name(cls):
        """The selected implementation, fixed for this UI process."""
        cls._get_backend()
        return cls._backend_name

    @classmethod
    def init(cls):
        return cls._get_backend().init()

    @classmethod
    def Window(cls, title, size, flags):
        return cls._get_backend().Window(title, size, flags=flags)

    @classmethod
    def Renderer(cls, window, flags):
        return cls._get_backend().Renderer(window, flags=flags)
