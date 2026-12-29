"""macOS generic password for this client only. No secret in argv, env or files."""

import ctypes as c
import json
import sys
from contextlib import ExitStack

from .providers import Failure, require

SERVICE = "Real2Sim.TokenLink"
ACCOUNT = "local-client"


def framework(name):
    return c.CDLL("/System/Library/Frameworks/" + name + ".framework/" + name)


def item(credentials=None):
    require(sys.platform == "darwin", "keychain_requires_mac")
    cf = framework("CoreFoundation")
    sec = framework("Security")
    ptr = c.c_void_p
    size = c.c_long

    def function(lib, name, res, *signature):
        f = getattr(lib, name)
        f.argtypes = signature
        f.restype = res
        return f

    release = function(cf, "CFRelease", None, ptr)
    new = function(cf, "CFDictionaryCreateMutable", ptr, ptr, size, ptr, ptr)
    setval = function(cf, "CFDictionarySetValue", None, ptr, ptr, ptr)
    string = function(cf, "CFStringCreateWithCString", ptr, ptr, c.c_char_p, c.c_uint32)
    data = function(cf, "CFDataCreate", ptr, ptr, c.c_char_p, size)
    length = function(cf, "CFDataGetLength", size, ptr)
    bytes_ptr = function(cf, "CFDataGetBytePtr", ptr, ptr)
    search = function(sec, "SecItemCopyMatching", c.c_int32, ptr, ptr)
    add = function(sec, "SecItemAdd", c.c_int32, ptr, ptr)
    update = function(sec, "SecItemUpdate", c.c_int32, ptr, ptr)

    def key(name):
        return ptr.in_dll(sec, "kSec" + name)

    with ExitStack() as scope:

        def own(v):
            require(bool(v), "keychain_allocation")
            scope.callback(release, v)
            return v

        def dictionary():
            return own(
                new(
                    None,
                    0,
                    c.byref(c.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
                    c.byref(c.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks")),
                )
            )

        def query():
            q = dictionary()
            setval(q, key("Class"), key("ClassGenericPassword"))
            for name, text in [("AttrService", SERVICE), ("AttrAccount", ACCOUNT)]:
                setval(q, key(name), own(string(None, text.encode(), 0x08000100)))
            return q

        q = query()
        if credentials is not None:
            raw = json.dumps(credentials).encode()
            secret = own(data(None, raw, len(raw)))
            setval(q, key("ValueData"), secret)
            status = add(q, None)
            if status == -25299:
                change = dictionary()
                setval(change, key("ValueData"), secret)
                status = update(query(), change)
            if status:
                raise Failure("keychain_save_" + str(status))
            return
        setval(q, key("ReturnData"), ptr.in_dll(cf, "kCFBooleanTrue"))
        result = ptr()
        status = search(q, c.byref(result))
        if status:
            raise Failure("keychain_read_" + str(status))
        own(result)
        return json.loads(c.string_at(bytes_ptr(result), length(result)))
