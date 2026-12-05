""" Her entry in Windows' volume mixer: her name with her face, one slider for her voice and her chimes, in place of two "Python".

Each process names its own audio session through Core Audio, under a grouping that the mixer shows as one entry.
"""
# Imports
import ctypes
import logging
from ctypes import HRESULT, POINTER, c_uint, c_void_p, c_wchar_p
from typing import Any

import comtypes
import comtypes.client
from comtypes import COMMETHOD, GUID, IUnknown

from clairechan.modules import BUILT_IN

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
NAME: str = "Claire"
""" The name of the default character, which her entry shows before the config is read. """
ICON: str = f"{BUILT_IN / 'claire.ico'},0"
""" The icon file and the index of its image, as Core Audio takes them. """
GROUPING: GUID = GUID("{6C1E5F7A-3B2D-4C8E-9A41-C1A12E0C1A12}")
""" Shared by her two processes, so that the mixer shows their sessions as one. """
CLSID_MM_DEVICE_ENUMERATOR: GUID = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
RENDER, MULTIMEDIA = 0, 1
""" `eRender` and `eMultimedia`: the playback device Windows gives music and voices. """
CLSCTX_ALL: int = 23


# Classes
class IAudioSessionControl(IUnknown):
	_iid_ = GUID("{F4B1A599-7266-4319-A8CA-E70ACB11E8CD}")
	_methods_ = [  # noqa: RUF012
		COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_uint), "state")),
		COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(c_wchar_p), "name")),
		COMMETHOD([], HRESULT, "SetDisplayName", (["in"], c_wchar_p, "name"), (["in"], POINTER(GUID), "context")),
		COMMETHOD([], HRESULT, "GetIconPath", (["out"], POINTER(c_wchar_p), "path")),
		COMMETHOD([], HRESULT, "SetIconPath", (["in"], c_wchar_p, "path"), (["in"], POINTER(GUID), "context")),
		COMMETHOD([], HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "grouping")),
		COMMETHOD([], HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "grouping"), (["in"], POINTER(GUID), "context")),
	]


class IAudioSessionManager(IUnknown):
	_iid_ = GUID("{BFA971F1-4D5E-40BB-935E-967039BFBEE4}")
	_methods_ = [  # noqa: RUF012
		COMMETHOD(
			[], HRESULT, "GetAudioSessionControl", (["in"], POINTER(GUID), "session"), (["in"], c_uint, "flags"),
			(["out"], POINTER(POINTER(IAudioSessionControl)), "control"),
		),
	]


class IMMDevice(IUnknown):
	_iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
	_methods_ = [  # noqa: RUF012
		COMMETHOD(
			[], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], c_uint, "context"),
			(["in"], c_void_p, "parameters"), (["out"], POINTER(POINTER(IUnknown)), "interface"),
		),
	]


class IMMDeviceEnumerator(IUnknown):
	_iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
	_methods_ = [  # noqa: RUF012
		COMMETHOD(
			[], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "flow"), (["in"], c_uint, "mask"),
			(["out"], POINTER(c_void_p), "devices"),
		),
		COMMETHOD(
			[], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "flow"), (["in"], c_uint, "role"),
			(["out"], POINTER(POINTER(IMMDevice)), "device"),
		),
	]


# Functions
def name_session(name: str = NAME) -> None:
	""" Names this process's audio session `name`, after her, on the default playback device.
	It never stops the app: without an audio device, or on a Windows that refuses, the mixer keeps showing Python. """
	try:
		enumerator: Any = comtypes.client.CreateObject(CLSID_MM_DEVICE_ENUMERATOR, interface=IMMDeviceEnumerator)
		device: Any = enumerator.GetDefaultAudioEndpoint(RENDER, MULTIMEDIA)
		manager: Any = device.Activate(ctypes.byref(IAudioSessionManager._iid_), CLSCTX_ALL, None)
		control: Any = manager.QueryInterface(IAudioSessionManager).GetAudioSessionControl(None, 0)
		context = GUID()
		control.SetDisplayName(name or NAME, ctypes.byref(context))
		control.SetIconPath(ICON, ctypes.byref(context))
		control.SetGroupingParam(ctypes.byref(GROUPING), ctypes.byref(context))
	except (OSError, comtypes.COMError) as error:
		LOG.warning("Her entry in the volume mixer keeps the name Python: %s", error)

