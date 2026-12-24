"""Select one SDL implementation for the UI process, keeping window/renderer APIs shared."""

import os


class SdlBackendChoice:
    """Picks the SDL implementation: PYUI_SDL_BACKEND if set, else what the device asks for."""

    def choose(self):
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
        return implementation()


class SdlBackend:
    """Holds the UI process's SDL implementation, as Device holds the device:
    SdlBackend.get_backend().Window(...). Display sets it once, before SDL starts."""
    _impl = None

    @staticmethod
    def init(impl):
        SdlBackend._impl = impl

    @staticmethod
    def get_backend():
        return SdlBackend._impl
