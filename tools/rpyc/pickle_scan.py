"""Static, non-executing inspection of Ren'Py pickle payloads.

``.rpyc`` slots contain a Python pickle of ``(data, statements)``. Unpickling
that stream executes ``REDUCE``/``NEWOBJ``/``GLOBAL`` opcodes, which is unsafe
for untrusted game data. This module therefore walks the opcode stream with
:func:`pickletools.genops` and evaluates only plain containers and scalars.
Class references stay inert :class:`Opaque` values, and constructor calls
become inert :class:`PickleObject` nodes that keep their arguments and state
without importing or calling anything.

That is enough to validate the container, read the fields the runtime needs
for compatibility checks (``data["version"]`` and ``data["key"]``) and rebuild
the object graph for structural inspection.
"""

from __future__ import annotations

import pickletools
from dataclasses import dataclass, field
from typing import Any

from .container import RpycError

MAX_OPCODES = 2_000_000
MAX_STACK_DEPTH = 1_000_000
MAX_MEMO_ENTRIES = 1_000_000
MAX_CONTAINER_ITEMS = 1_000_000


class _Mark:
    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "<MARK>"


MARK = _Mark()


@dataclass(frozen=True)
class Opaque:
    """A class reference or constructor result that was not executed."""

    module: str
    name: str

    def __str__(self) -> str:
        return f"{self.module}.{self.name}" if self.module else self.name


@dataclass(eq=False)
class PickleObject:
    """An instance rebuilt without importing or calling its class.

    ``module``/``name`` identify the class named in the pickle stream.
    ``args``/``kwargs`` hold the constructor arguments, ``state`` the object
    state supplied by ``BUILD`` and ``listitems``/``dictitems`` the data added
    afterwards. Nothing here is callable and no method of the original class is
    ever invoked.

    Identity comparison is deliberate: pickled graphs may be cyclic, so
    structural equality and recursive ``repr`` would not terminate.
    """

    module: str
    name: str
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    state: Any = None
    listitems: list[Any] = field(default_factory=list)
    dictitems: list[tuple[Any, Any]] = field(default_factory=list)

    @property
    def qualified_name(self) -> str:
        return f"{self.module}.{self.name}" if self.module else self.name

    def __str__(self) -> str:
        return self.qualified_name

    def __repr__(self) -> str:
        parts = [self.qualified_name]
        if self.args:
            parts.append(f"args={len(self.args)}")
        if self.kwargs:
            parts.append(f"kwargs={len(self.kwargs)}")
        if self.state is not None:
            parts.append("state")
        if self.listitems:
            parts.append(f"listitems={len(self.listitems)}")
        if self.dictitems:
            parts.append(f"dictitems={len(self.dictitems)}")
        return f"<PickleObject {' '.join(parts)}>"


@dataclass(frozen=True)
class PickleInfo:
    protocol: int
    opcode_count: int
    top_level: str
    is_script_tuple: bool
    version: int | None
    key: str | None
    data_keys: tuple[str, ...]
    globals: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "opcode_count": self.opcode_count,
            "top_level": self.top_level,
            "is_script_tuple": self.is_script_tuple,
            "version": self.version,
            "key": self.key,
            "data_keys": list(self.data_keys),
            "globals": list(self.globals),
        }


def _pop(stack: list[Any], position: int) -> Any:
    if not stack:
        raise RpycError(f"pickle stack underflow at byte {position}")
    return stack.pop()


def _pop_to_mark(stack: list[Any], position: int) -> list[Any]:
    items: list[Any] = []
    while stack:
        item = stack.pop()
        if item is MARK:
            items.reverse()
            return items
        items.append(item)
    raise RpycError(f"pickle MARK not found at byte {position}")


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (Opaque, PickleObject)):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("latin-1")
    return repr(value)


def _label(value: Any) -> str | None:
    if isinstance(value, (Opaque, PickleObject)):
        return str(value)
    return None


def _set_memo(memo: dict[int, Any], index: int, value: Any) -> None:
    if len(memo) >= MAX_MEMO_ENTRIES:
        raise RpycError(f"pickle memo exceeds {MAX_MEMO_ENTRIES} entries")
    memo[index] = value


def _get_memo(memo: dict[int, Any], index: int, position: int) -> Any:
    try:
        return memo[index]
    except KeyError:
        raise RpycError(
            f"pickle references missing memo entry {index} at byte {position}"
        ) from None


def _split_opaque(value: Any) -> tuple[str, str]:
    if isinstance(value, (Opaque, PickleObject)):
        return value.module, value.name
    return "builtins", _as_text(value)


def _new_object(
    cls: Any,
    args: Any,
    kwargs: Any = None,
) -> PickleObject:
    """Build an inert object node from a class reference and its arguments."""

    module, name = _split_opaque(cls)

    if isinstance(args, tuple):
        items = args
    elif isinstance(args, list):
        items = tuple(args)
    else:
        items = (args,)

    if len(items) > MAX_CONTAINER_ITEMS:
        raise RpycError("pickle object has too many constructor arguments")

    if not isinstance(kwargs, dict):
        kwargs = {}
    if len(kwargs) > MAX_CONTAINER_ITEMS:
        raise RpycError("pickle object has too many keyword arguments")

    return PickleObject(
        module=module,
        name=name,
        args=items,
        kwargs=dict(kwargs),
    )


@dataclass(frozen=True)
class PlainPickle:
    """A pickle reconstructed without executing any of it."""

    value: Any
    protocol: int
    opcode_count: int
    globals: tuple[str, ...]


def reconstruct_pickle(payload: bytes) -> PlainPickle:
    """Rebuild a pickle's data without importing or calling anything.

    Scalars and built-in containers are reconstructed; class references become
    :class:`Opaque` and constructor calls become :class:`PickleObject` nodes
    that retain their arguments, state and appended items. This is safe for
    untrusted input because no opcode is ever executed.
    """

    stack: list[Any] = []
    memo: dict[int, Any] = {}
    globals_seen: set[str] = set()
    protocol = 0
    opcode_count = 0
    result: Any = None

    def note_global(module: Any, name: Any) -> Opaque:
        opaque = Opaque(_as_text(module), _as_text(name))
        globals_seen.add(str(opaque))
        return opaque

    try:
        for opcode, arg, position in pickletools.genops(payload):
            opcode_count += 1
            if opcode_count > MAX_OPCODES:
                raise RpycError(f"pickle exceeds {MAX_OPCODES} opcodes")

            name = opcode.name

            if name == "PROTO":
                protocol = int(arg)
            elif name in ("FRAME", "STOP"):
                pass
            elif name == "MARK":
                stack.append(MARK)
            elif name == "POP":
                _pop(stack, position)
            elif name == "POP_MARK":
                _pop_to_mark(stack, position)
            elif name == "DUP":
                if not stack:
                    raise RpycError(f"pickle DUP on empty stack at byte {position}")
                stack.append(stack[-1])
            elif name == "NONE":
                stack.append(None)
            elif name == "NEWTRUE":
                stack.append(True)
            elif name == "NEWFALSE":
                stack.append(False)
            elif name in (
                "INT",
                "BININT",
                "BININT1",
                "BININT2",
                "LONG",
                "LONG1",
                "LONG4",
            ):
                stack.append(int(arg))
            elif name in ("FLOAT", "BINFLOAT"):
                stack.append(float(arg))
            elif name in (
                "STRING",
                "BINSTRING",
                "SHORT_BINSTRING",
                "UNICODE",
                "BINUNICODE",
                "SHORT_BINUNICODE",
                "BINUNICODE8",
            ):
                stack.append(arg)
            elif name in (
                "BINBYTES",
                "SHORT_BINBYTES",
                "BINBYTES8",
                "BYTEARRAY8",
            ):
                stack.append(bytes(arg))
            elif name == "EMPTY_LIST":
                stack.append([])
            elif name == "EMPTY_TUPLE":
                stack.append(())
            elif name == "EMPTY_DICT":
                stack.append({})
            elif name == "EMPTY_SET":
                stack.append(set())
            elif name == "LIST":
                items = _pop_to_mark(stack, position)
                if len(items) > MAX_CONTAINER_ITEMS:
                    raise RpycError("pickle list exceeds item limit")
                stack.append(items)
            elif name == "TUPLE":
                items = _pop_to_mark(stack, position)
                if len(items) > MAX_CONTAINER_ITEMS:
                    raise RpycError("pickle tuple exceeds item limit")
                stack.append(tuple(items))
            elif name in ("TUPLE1", "TUPLE2", "TUPLE3"):
                count = int(name[-1])
                items = [_pop(stack, position) for _ in range(count)]
                items.reverse()
                stack.append(tuple(items))
            elif name == "DICT":
                items = _pop_to_mark(stack, position)
                if len(items) % 2:
                    raise RpycError(
                        f"pickle DICT has odd item count at byte {position}"
                    )
                mapping: dict[Any, Any] = {}
                for key, value in zip(items[0::2], items[1::2]):
                    try:
                        mapping[key] = value
                    except TypeError:
                        mapping[Opaque("builtins", "unhashable")] = value
                stack.append(mapping)
            elif name == "APPEND":
                value = _pop(stack, position)
                target = _pop(stack, position)
                if isinstance(target, list):
                    if len(target) >= MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle list exceeds item limit")
                    target.append(value)
                elif isinstance(target, PickleObject):
                    if len(target.listitems) >= MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle object exceeds item limit")
                    target.listitems.append(value)
                stack.append(target)
            elif name == "APPENDS":
                items = _pop_to_mark(stack, position)
                target = _pop(stack, position)
                if isinstance(target, list):
                    if len(target) + len(items) > MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle list exceeds item limit")
                    target.extend(items)
                elif isinstance(target, PickleObject):
                    if len(target.listitems) + len(items) > MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle object exceeds item limit")
                    target.listitems.extend(items)
                stack.append(target)
            elif name == "SETITEM":
                value = _pop(stack, position)
                key = _pop(stack, position)
                target = _pop(stack, position)
                if isinstance(target, dict):
                    try:
                        target[key] = value
                    except TypeError:
                        target[Opaque("builtins", "unhashable")] = value
                elif isinstance(target, PickleObject):
                    if len(target.dictitems) >= MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle object exceeds item limit")
                    target.dictitems.append((key, value))
                stack.append(target)
            elif name == "SETITEMS":
                items = _pop_to_mark(stack, position)
                target = _pop(stack, position)
                if isinstance(target, dict):
                    if len(items) % 2:
                        raise RpycError(
                            f"pickle SETITEMS has odd item count at byte {position}"
                        )
                    if len(target) + len(items) // 2 > MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle dict exceeds item limit")
                    for key, value in zip(items[0::2], items[1::2]):
                        try:
                            target[key] = value
                        except TypeError:
                            target[Opaque("builtins", "unhashable")] = value
                elif isinstance(target, PickleObject):
                    if len(items) % 2:
                        raise RpycError(
                            f"pickle SETITEMS has odd item count at byte {position}"
                        )
                    if len(target.dictitems) + len(items) // 2 > MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle object exceeds item limit")
                    for key, value in zip(items[0::2], items[1::2]):
                        target.dictitems.append((key, value))
                stack.append(target)
            elif name == "ADDITEMS":
                items = _pop_to_mark(stack, position)
                target = _pop(stack, position)
                if isinstance(target, set):
                    for item in items:
                        try:
                            target.add(item)
                        except TypeError:
                            target.add(Opaque("builtins", "unhashable"))
                elif isinstance(target, PickleObject):
                    if len(target.listitems) + len(items) > MAX_CONTAINER_ITEMS:
                        raise RpycError("pickle object exceeds item limit")
                    target.listitems.extend(items)
                stack.append(target)
            elif name == "FROZENSET":
                items = _pop_to_mark(stack, position)
                try:
                    stack.append(frozenset(items))
                except TypeError:
                    stack.append(Opaque("builtins", "frozenset"))
            elif name == "MEMOIZE":
                _set_memo(memo, len(memo), stack[-1] if stack else None)
            elif name in ("BINPUT", "LONG_BINPUT", "PUT"):
                _set_memo(memo, int(arg), stack[-1] if stack else None)
            elif name in ("BINGET", "LONG_BINGET", "GET"):
                stack.append(_get_memo(memo, int(arg), position))
            elif name == "GLOBAL":
                module, _, attr = str(arg).partition(" ")
                stack.append(note_global(module, attr))
            elif name == "STACK_GLOBAL":
                attr = _pop(stack, position)
                module = _pop(stack, position)
                stack.append(note_global(module, attr))
            elif name == "REDUCE":
                args = _pop(stack, position)
                func = _pop(stack, position)
                label = _label(func)
                if label is not None:
                    globals_seen.add(label)
                stack.append(_new_object(func, args))
            elif name == "NEWOBJ":
                args = _pop(stack, position)  # args
                cls = _pop(stack, position)
                stack.append(_new_object(cls, args))
            elif name == "NEWOBJ_EX":
                kwargs = _pop(stack, position)  # kwargs
                args = _pop(stack, position)  # args
                cls = _pop(stack, position)
                stack.append(_new_object(cls, args, kwargs))
            elif name == "BUILD":
                state = _pop(stack, position)  # state
                obj = _pop(stack, position)
                if isinstance(obj, PickleObject):
                    obj.state = state
                    stack.append(obj)
                elif isinstance(obj, Opaque):
                    stack.append(
                        PickleObject(module=obj.module, name=obj.name, state=state)
                    )
                else:
                    stack.append(obj)
            elif name == "INST":
                module, _, attr = str(arg).partition(" ")
                items = _pop_to_mark(stack, position)
                stack.append(_new_object(note_global(module, attr), tuple(items)))
            elif name == "OBJ":
                items = _pop_to_mark(stack, position)
                cls = items[0] if items else None
                label = _label(cls)
                if label is not None:
                    globals_seen.add(label)
                stack.append(_new_object(cls, tuple(items[1:])))
            elif name in ("EXT1", "EXT2", "EXT4"):
                stack.append(note_global("copyreg", "extension"))
            elif name in ("PERSID", "BINPERSID"):
                _pop(stack, position)
                stack.append(note_global("pickle", "persistent_id"))
            elif name in ("NEXT_BUFFER", "READONLY_BUFFER"):
                stack.append(note_global("pickle", "buffer"))
            else:  # pragma: no cover - new/unknown opcode
                raise RpycError(
                    f"unsupported pickle opcode {name} at byte {position}"
                )

            if len(stack) > MAX_STACK_DEPTH:
                raise RpycError(f"pickle stack exceeds {MAX_STACK_DEPTH} entries")

        if stack:
            result = stack[-1]
    except RpycError:
        raise
    except (ValueError, IndexError, KeyError, TypeError, OverflowError) as exc:
        raise RpycError(f"malformed pickle: {exc}") from exc

    return PlainPickle(
        value=result,
        protocol=protocol,
        opcode_count=opcode_count,
        globals=tuple(sorted(globals_seen)),
    )


def scan_pickle(payload: bytes) -> PickleInfo:
    """Walk a pickle stream and return structural metadata.

    Raises :class:`RpycError` for malformed streams or limit violations.
    """

    plain = reconstruct_pickle(payload)
    result = plain.value

    is_script_tuple = (
        isinstance(result, tuple)
        and len(result) == 2
        and isinstance(result[0], dict)
        and isinstance(result[1], (list, tuple))
    )

    version: int | None = None
    key: str | None = None
    data_keys: tuple[str, ...] = ()
    if is_script_tuple:
        data = result[0]
        candidate = data.get("version")
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            version = candidate
        candidate = data.get("key")
        if isinstance(candidate, str):
            key = candidate
        data_keys = tuple(sorted(str(k) for k in data.keys() if isinstance(k, str)))

    return PickleInfo(
        protocol=plain.protocol,
        opcode_count=plain.opcode_count,
        top_level=type(result).__name__,
        is_script_tuple=is_script_tuple,
        version=version,
        key=key,
        data_keys=data_keys,
        globals=plain.globals,
    )


def format_tree(
    value: Any,
    *,
    max_depth: int = 8,
    max_items: int = 12,
    max_text: int = 60,
) -> list[str]:
    """Render a reconstructed value as an indented, bounded tree.

    This is a debugging aid for the audited loader, not a Ren'Py AST. It shows
    the object graph the pickle actually contains: class names, scalar state
    fields and nested containers. Cycles are detected by identity.
    """

    lines: list[str] = []
    active: set[int] = set()

    def scalar(item: Any) -> str | None:
        if isinstance(item, str):
            text = item if len(item) <= max_text else item[:max_text] + "..."
            return repr(text)
        if item is None or isinstance(item, (bool, int, float)):
            return repr(item)
        if isinstance(item, (bytes, bytearray)):
            return f"<bytes {len(item)}>"
        return None

    def key_text(item: Any) -> str:
        text = scalar(item)
        if text is not None:
            return text
        if isinstance(item, (Opaque, PickleObject)):
            return str(item)
        return f"<{type(item).__name__}>"

    def walk(item: Any, depth: int, prefix: str) -> None:
        if depth > max_depth:
            lines.append(f"{prefix}...")
            return

        text = scalar(item)
        if text is not None:
            lines.append(prefix + text)
            return

        if isinstance(item, PickleObject):
            if id(item) in active:
                lines.append(f"{prefix}<cycle {item.qualified_name}>")
                return
            active.add(id(item))
            lines.append(prefix + item.qualified_name)

            child = prefix + "  "
            if item.args:
                lines.append(f"{child}args[{len(item.args)}]")
                for arg in item.args[:max_items]:
                    walk(arg, depth + 1, child + "  ")
            if item.kwargs:
                lines.append(f"{child}kwargs[{len(item.kwargs)}]")
                for name in sorted(item.kwargs, key=str)[:max_items]:
                    walk(item.kwargs[name], depth + 1, child + "  ")

            if isinstance(item.state, dict):
                fields = [
                    (key, val)
                    for key, val in item.state.items()
                    if isinstance(key, str)
                ]
                for name, val in sorted(fields)[:max_items]:
                    inline = scalar(val)
                    if inline is not None:
                        lines.append(f"{child}{name}={inline}")
                    else:
                        lines.append(f"{child}{name}:")
                        walk(val, depth + 1, child + "  ")
            elif item.state is not None:
                lines.append(f"{child}state:")
                walk(item.state, depth + 1, child + "  ")

            if item.listitems:
                lines.append(f"{child}items[{len(item.listitems)}]")
                for entry in item.listitems[:max_items]:
                    walk(entry, depth + 1, child + "  ")
            if item.dictitems:
                lines.append(f"{child}entries[{len(item.dictitems)}]")
                for key, val in item.dictitems[:max_items]:
                    lines.append(f"{child}  {key_text(key)}:")
                    walk(val, depth + 2, child + "    ")

            active.discard(id(item))
            return

        if isinstance(item, (list, tuple)):
            if id(item) in active:
                lines.append(f"{prefix}<cycle>")
                return
            active.add(id(item))
            lines.append(f"{prefix}[{len(item)}]")
            for entry in item[:max_items]:
                walk(entry, depth + 1, prefix + "  ")
            active.discard(id(item))
            return

        if isinstance(item, dict):
            if id(item) in active:
                lines.append(f"{prefix}<cycle>")
                return
            active.add(id(item))
            lines.append(f"{prefix}{{{len(item)}}}")
            for key in list(item)[:max_items]:
                lines.append(f"{prefix}  {key_text(key)}:")
                walk(item[key], depth + 2, prefix + "    ")
            active.discard(id(item))
            return

        if isinstance(item, (set, frozenset)):
            lines.append(f"{prefix}set[{len(item)}]")
            for entry in list(item)[:max_items]:
                walk(entry, depth + 1, prefix + "  ")
            return

        lines.append(f"{prefix}<{type(item).__name__}>")

    walk(value, 0, "")
    return lines
