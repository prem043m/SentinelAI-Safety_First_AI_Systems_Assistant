"""Windows Credential Manager integration using ctypes advapi32 (zero extra dependencies)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from typing import Protocol


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168


class CredentialStorageError(RuntimeError):
    """Raised when credential storage is unavailable or a Windows API call fails."""


class CredentialBackend(Protocol):
    """Protocol for credential storage backends (real Windows Vault or test mock)."""

    def is_supported(self) -> bool: ...
    def read(self, target_name: str) -> str | None: ...
    def write(self, target_name: str, username: str, secret: str) -> None: ...
    def delete(self, target_name: str) -> bool: ...


if sys.platform == "win32":

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _CREDENTIAL_ATTRIBUTE(ctypes.Structure):
        _fields_ = [
            ("Keyword", wintypes.LPWSTR),
            ("Flags", wintypes.DWORD),
            ("ValueSize", wintypes.DWORD),
            ("Value", ctypes.POINTER(ctypes.c_byte)),
        ]

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", _FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.POINTER(_CREDENTIAL_ATTRIBUTE)),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _PCREDENTIALW = ctypes.POINTER(_CREDENTIALW)


class WindowsCredentialManager:
    """Reads, writes, and deletes generic credentials in Windows Credential Manager."""

    def __init__(self) -> None:
        self._advapi32 = getattr(ctypes, "windll", None).advapi32 if sys.platform == "win32" else None
        if self._advapi32 is not None:
            self._advapi32.CredReadW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.POINTER(_PCREDENTIALW),
            ]
            self._advapi32.CredReadW.restype = wintypes.BOOL
            self._advapi32.CredWriteW.argtypes = [_PCREDENTIALW, wintypes.DWORD]
            self._advapi32.CredWriteW.restype = wintypes.BOOL
            self._advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
            self._advapi32.CredDeleteW.restype = wintypes.BOOL
            self._advapi32.CredFree.argtypes = [ctypes.c_void_p]
            self._advapi32.CredFree.restype = None

    def is_supported(self) -> bool:
        return sys.platform == "win32" and self._advapi32 is not None

    def read(self, target_name: str) -> str | None:
        if not self.is_supported():
            return None
        cred_ptr = _PCREDENTIALW()
        ok = self._advapi32.CredReadW(target_name, CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr))
        if not ok:
            err = ctypes.GetLastError()
            if err == _ERROR_NOT_FOUND:
                return None
            raise CredentialStorageError(f"CredReadW failed for '{target_name}' (Win32 error {err}).")
        try:
            cred = cred_ptr.contents
            size = int(cred.CredentialBlobSize)
            if size <= 0 or not cred.CredentialBlob:
                return ""
            raw = ctypes.string_at(cred.CredentialBlob, size)
            return raw.decode("utf-16-le", errors="strict")
        finally:
            self._advapi32.CredFree(cred_ptr)

    def write(self, target_name: str, username: str, secret: str) -> None:
        if not self.is_supported():
            raise CredentialStorageError("Windows Credential Manager is unsupported on this platform.")
        encoded = (secret or "").encode("utf-16-le")
        buf = (ctypes.c_byte * len(encoded)).from_buffer_copy(encoded) if encoded else None
        cred = _CREDENTIALW()
        cred.Flags = 0
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = target_name
        cred.Comment = "SentinelAI Provider Credential"
        cred.CredentialBlobSize = len(encoded)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)) if buf is not None else None
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.AttributeCount = 0
        cred.Attributes = None
        cred.TargetAlias = None
        cred.UserName = username

        ok = self._advapi32.CredWriteW(ctypes.byref(cred), 0)
        if not ok:
            err = ctypes.GetLastError()
            raise CredentialStorageError(f"CredWriteW failed for '{target_name}' (Win32 error {err}).")

    def delete(self, target_name: str) -> bool:
        if not self.is_supported():
            raise CredentialStorageError("Windows Credential Manager is unsupported on this platform.")
        ok = self._advapi32.CredDeleteW(target_name, CRED_TYPE_GENERIC, 0)
        if not ok:
            err = ctypes.GetLastError()
            if err == _ERROR_NOT_FOUND:
                return False
            raise CredentialStorageError(f"CredDeleteW failed for '{target_name}' (Win32 error {err}).")
        return True


_DEFAULT_BACKEND: CredentialBackend = WindowsCredentialManager()


def get_credential_backend() -> CredentialBackend:
    return _DEFAULT_BACKEND


def set_credential_backend(backend: CredentialBackend) -> None:
    global _DEFAULT_BACKEND
    _DEFAULT_BACKEND = backend


def build_target_name(provider_id: str, env_var: str) -> str:
    return f"SentinelAI/{provider_id.strip().lower()}/{env_var.strip()}"
