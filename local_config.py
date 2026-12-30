"""Windows DPAPI protects installation secrets for the dedicated Windows user."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path


class Blob(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_byte))]


def crypt(data, decrypt=False):
    if os.name!='nt': raise RuntimeError('Windows DPAPI is required for customer configuration.')
    buffer=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_byte)))
    target=Blob()
    function=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not function(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):
        raise ctypes.WinError()
    try: return ctypes.string_at(target.data,target.size)
    finally: ctypes.windll.kernel32.LocalFree(target.data)


def save_config(directory, settings):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    target=directory/'settings.dpapi'
    temporary=directory/'settings.dpapi.tmp'
    temporary.write_bytes(crypt(json.dumps(settings).encode()))
    temporary.replace(target)


def read_config(directory):
    return json.loads(crypt((Path(directory)/'settings.dpapi').read_bytes(),decrypt=True))


def load_config(directory):
    settings=read_config(directory)
    for key,value in settings.items(): os.environ[key]=str(value)
    os.environ['POSTLANE_DATA_DIR']=str(Path(directory).resolve())
    return settings
