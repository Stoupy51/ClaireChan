from ctypes import Structure, c_void_p
from typing import Any

COINIT_MULTITHREADED: int

def CoInitializeEx(flags: int | None = None) -> None: ...

class COMError(Exception): ...

class GUID(Structure):
	def __init__(self, name: str = ...) -> None: ...

class IUnknown(c_void_p):
	_iid_: GUID
	_methods_: list[Any]
	def QueryInterface[T](self, interface: type[T]) -> T: ...

def COMMETHOD(idlflags: list[Any], restype: Any, methodname: str, *argspec: Any) -> Any: ...
