"""Ardzy - a password kept on this PC so that only this Windows user can read it (Windows data protection, DPAPI).

protect(text) gives a line of text for the settings file, unprotect(line) the password again. On another system,
for another user or on another PC there is nothing to keep it safe with: both return None, and the app asks again."""
import base64, ctypes, os

UI_FORBIDDEN = 1                       # CRYPTPROTECT_UI_FORBIDDEN: never a window, an error instead


class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_char))]


def _crypt(name, data):
    if os.name != 'nt':
        return None
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(src), None, None, None, None, UI_FORBIDDEN, ctypes.byref(dst)):
        return None
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.data, ctypes.c_void_p))


def protect(text):
    data = _crypt('CryptProtectData', text.encode('utf-8'))
    return base64.b64encode(data).decode('ascii') if data else None


def unprotect(line):
    try:
        data = _crypt('CryptUnprotectData', base64.b64decode(line or '', validate=True))
        return data.decode('utf-8') if data else None
    except (TypeError, ValueError):
        return None
