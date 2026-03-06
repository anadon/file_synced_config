#!/usr/bin/env python3
"""
Provide a IPC safe, file synced data structure.

This was made with the goal of having a more IPC friendly and config like
interface for having a compound data structure transparently and safely
function as a configuration file, an in memory data structure, and local IPC
mechanism which works across all platforms.

By providing the path which `class syncedConfig` operates on, you may use it
as you would any list or dict, except the use of `.__resolve__()` on read accesses
to a final target item.  This is because it is, at time of writing, found to
be impossible to otherwise distinguish between the lookup mechanisms which
wrap lookups and values with the values themselves.

Every effort has been taken to make differences between use as a transparent
list or dict nested structure minimized. If you find ways to further improve
upon this interface, please contact the author with your proposal.
"""

from copy import deepcopy
from pathlib import Path
from tempfile import mkstemp
from typing import Any, Callable, Never, TypeAlias
import math
import operator
import os

from filelock import ReadWriteLock
from ruamel.yaml import YAML

YAMLValue: TypeAlias = (
    dict[str | int, Any] | list[Any] | str | float | int | bool | None
)

ImmutableState: TypeAlias = Any
SharedState: TypeAlias = Any | None
LocalState: TypeAlias = Any
Key: TypeAlias = Any
Value: TypeAlias = Any

GetFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState, Key], Tuple[ImmutableState, SharedState, LocalState]]
SetFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState, Value], None]
ResolveFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState], Value]
GetLockFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState], object | None]

def unreachable() -> Never:
    """
    Wrapper for a mechanism to indicate that some branch should not be
    possible to reach.

    args:
        None

    returns:
        Never

    raises:
        AssertionError: The case that it shouldn't ever be possible to reach this code.
    """
    raise RuntimeError("Unreachable code reached.")


def str_index_into_list_exception(key: str) -> Never:
    """
    Wraps a re-used Exception and verbiage about using str access into 'int'
    only access types.

    args:
        key -> str: The problematic access item used because it is a 'str'
            and not a 'int'.

    returns
        Never

    raises:
        IndexError
    """
    raise IndexError(f"cannot use value {key!r} as a numerical index into a 'list'.")


def get_caller_stack():
    return [
        frame_info.frame.f_code.co_qualname
        for frame_info in inspect.stack()
    ]
