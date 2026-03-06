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


def resolve_lookup(content: dict | list, path: list[str | int]) -> YAMLValue:
    """
    A centralized mechanism for accessing a nested item according to a path
    composed of various key or index accesses.

    args:
        content -> dict | list: The compound datastructure which needs to be
            safely navigated.
        path -> list[str | int]: The sequence of keys or indicies which have
            been selected to access into the compond datastructure.

    returns:
        The final item at the access pattern.  This itself may be a basic or
        primitive type, but may still be a very complex datastructure.

    raises:
        IndexError
        LookupError
    """
    if not path:
        return content

    deeper_content: YAMLValue
    koi: str | int = path[0]
    if isinstance(content, dict):
        deeper_content = content[koi]
    elif isinstance(content, list):
        if isinstance(koi, str):
            str_index_into_list_exception(koi)
        deeper_content = content[koi]
    else:
        raise LookupError("Cannot index into a type which is not a dict or list.")

    if len(path) > 1:
        for koi in path[1:]:
            if isinstance(deeper_content, dict):
                deeper_content = deeper_content[koi]
            elif isinstance(deeper_content, list):
                if isinstance(koi, str):
                    raise IndexError(
                        f"cannot use value {koi!r} as a numberical index into a 'list'."
                    )
                deeper_content = deeper_content[koi]
            else:
                raise LookupError(
                    f"Cannot index into a type which is not a 'dict' or 'list'.  Found '{deeper_content}: {type(deeper_content)}' with lookup value '{koi}: {type(koi)}'."
                )

    return deeper_content


def __common_setattr__(
    root: syncedConfig,  # noqa: F821
    path: list[str | int],
    value: YAMLValue,
) -> None:
    """
    Since setting values in the compound datastructure is a common pattern and
    needed in a few different locations, we contralize the `__setattr__()`'s
    and delegate all of their functionality here.

    args:
        root -> synchedConfig: The root object tracking the whole file and RAM
            representation of the compound datastructure.
        path -> list[str | int]: The access pattern to the desired location
            which will be assigned to.
        key_or_index -> str | int: The final accessor, since we do allow some
            more complex behavior. It is also less validated than the resp of
            `path` initially, and so that checking happens here.
        value -> YAMLValue: The thing we
            want to assign to the synchronized datastructure.

    returns:
        None

    raises:
        LookupError
        IndexError
    """

    # Navigate to the intended data structure

    if not path:
        # Re-assigning root structure.
        __write_file__(root, value)
        return

    full_content: YAMLValue = __load_file__(root)

    if not isinstance(full_content, (list, dict)):
        raise LookupError("Cannot access subvalue of a primitive type.")
    content: YAMLValue = resolve_lookup(full_content, path[:-1])

    # Validate the final access
    if not isinstance(path[-1], (int, str)):
        raise LookupError(f"Lookup value {path[-1]!r} is not a 'str' or 'int'.")

    # Handle the actual assignment
    if isinstance(content, list):
        if isinstance(path[-1], int):
            _ = resolve_lookup(full_content, path)
            if path[-1] >= len(content):
                unreachable()
            else:
                content[path[-1]] = value
        elif isinstance(path[-1], str):
            raise IndexError("Cannot use a 'str' to access elements in a 'list'.")
        else:
            unreachable()
    elif isinstance(content, dict):
        if isinstance(path[-1], int):
            content[path[-1]] = value
        elif isinstance(path[-1], str):
            content[path[-1]] = value
        else:
            unreachable()
    else:
        unreachable()

    # Update the on disk representation
    __write_file__(root, full_content)


def __write_file__(
    root: syncedConfig,  # noqa: F821
    content: YAMLValue,
) -> None:
    """
    There isn't an actually transparent way to keep RAM and file identical.
    To compensate, we constantly read and write for each access. Here's where
    writing is centralized.

    args:
        root -> syncedConfig: The central structure used to coordinate the in
            RAM and on file representation of the datastructure.
        content -> YAMLValue: What we're writing down to the file so that it
            reflects RAM.

    returns:
        None

    raises:
        None
    """

    file_descriptor, file_path = mkstemp(dir=root.__fp__.parent)
    with os.fdopen(file_descriptor, "w", encoding="utf-8") as tmp_file:
        yaml = YAML()
        yaml.dump(content, tmp_file)
        tmp_file.flush()
        os.fsync(tmp_file.fileno())
    os.replace(file_path, root.__fp__)
    dir_fd = os.open(root.__fp__.parent, flags=os.O_RDWR)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def __load_file__(root: syncedConfig, default=None) -> YAMLValue:  # noqa: F821
    """
    There isn't an actually transparent way to keep RAM and file identical.
    To compensate, we constantly read and write for each access. Here's where
    reading is centralized.  On empty file, `None` ("null") is returned.

    args:
        root -> synchedConfig: The central structure used to coordinate the in
             RAM and on file representation of the datastructure.

    returns:
        A YAML valid value representing what is on file. This is used to
        synchronize from file to RAM.

    raises:
        None
    """
    if not root.__fp__.exists():
        return default

    with open(root.__fp__, "r", encoding="utf-8") as config_file:
        yaml = YAML()
        return yaml.load(config_file.read())


def proxy_resolve(immutable_state, shared_state, local_state):
    full_content: YAMLValue = __load_file__(root)
    if not isinstance(full_content, (dict, list)):
        if path:
            raise LookupError(
                "Cannot access contained elements in a non-container "
                f"itype. Trying to access like '{full_content} -> "
                f"{type(full_content)}{path}'"
            )
        return full_content
    return resolve_lookup(full_content, path)


def synced_config(fp: Path | str) -> TypeProxy:

    return TypeProxy(
        immutable_state=Path(fp),
        shared_state=ReadWriteLock(Path(fp)), 
        local_state=[],
        proxy_getattr=proxy_getattr,
        proxy_setattr=proxy_setattr,
        proxy_getitem=proxy_getitem,
        proxy_setitem=proxy_setitem,
        proxy_resolve=proxy_resolve,
        get_nonmutating_lock=get_reader_lock, 
        get_mutating_lock=get_writer_lock,
    )

class syncedConfig(TypeProxy):
    """
    The central coordinating class, needed to track the file path and the file locking.

    TODO: figure out what the behavior should be if the file is deleted after
    the confirmation of its existence here.
    """

    __fp__: Path = Path("")
    __lock__: ReadWriteLock

    def __init__(self, fp: Path | str):
        """
        Create the file we're using if nessecary, and set up locking
        mechanisms.

        args:
            fp -> Path | str: Where we're using for the config file.

        returns:
            None

        raises:
            OSError
        """

        self.__fp__ = Path(fp)
        self.__lock__ = ReadWriteLock(self.__fp__, is_singleton=True)

        if self.__fp__.exists():
            if not self.__fp__.is_file():
                raise OSError(f"Path at {self.__fp__!r} exists, but is not a file.")
            if not os.access(self.__fp__, os.R_OK):
                raise OSError(f"Read permission on {self.__fp__!r} is not allowed")
            if not os.access(self.__fp__, os.W_OK):
                raise OSError(f"Write permission on {self.__fp__!r} is not allowed")
        else:
            with self.__lock__.write_lock():
                __write_file__(self, None)

        with self.__lock__.read_lock():
            try:
                # Just to make sure we're dealing with a valid file.
                _ = __load_file__(self)
            except Exception as e:
                raise SyntaxError(
                    f"File at {self.fp!r} is not a parsable YAML file."
                ) from e

    def __getattr__(
        self, key_or_index: str | int
    ) -> __data_access_class__ | Path | ReadWriteLock:  # noqa: F821
        """
        Accessor override in order to allow acting as if this were a dict or
        list in order to allow for transparent datastructure usage.

        args:
            key_or_index -> str | int: Assuming the current level wrapped
                value is a 'dict' or 'list', this is the value used to access
                a contained item.

        returns:
            Generally, if it hits here, that means the requested item is not
            in self.__dict__.  So that means we return a value wrapper,
            `class __data_access_class__`.  But for the sake of argument, we
            also try to return again the internal hidden variables if they are
            requested and it makes it here.

        raises:
            None
        """
        if key_or_index == "__fp__":
            return self.__fp__
        if key_or_index == "__lock__":
            return self.__lock__

        return __data_access_class__(self, [key_or_index])

    def __setattr__(self, key_or_index: str | int, value: YAMLValue) -> None:
        """
        We also intercept writes to this class as they should always (except
        for in `self.__init__()`) be rediected to the datastructure we're
        acting as a shim for. So we readd the whole on file contents into
        RAM, alter the RAM representation, and write that change back to file
        atomically. This is a slow operation.

        args:
            key_or_index-> str | int: The key or index we're going to write
                at.
            value-> YAMLValue: The value we're writing at that location.

        returns:
            None

        raises:
            None
        """
        if key_or_index in ("__fp__", "__lock__"):
            if not isinstance(key_or_index, str):
                unreachable()
            super().__setattr__(key_or_index, value)
        else:
            with self.__lock__.write_lock():
                __common_setattr__(self, [key_or_index], value)


class __data_access_class__:
    """
    To complement and complete `class synchedConfig`, we use this to wrap
    further nested access so that we don't pollute the internals of
    `class synchedConfig` and still handle arbitrarily complex access
    patterns.
    """

    __root__: syncedConfig
    __path__: list[str | int]

    def __init__(self, root: syncedConfig, path: list[str | int]):
        """
        Track the root we might need later for writing back to file, and the
        path that has so far been constructed in order to navigate the
        datastructure.

        args:
            root -> syncedConfig: The central coordinating class.
            path -> list[str | int]: The access pattern used to navigate the
                data structure we are acting as a shim for.

        returns:
            None

        raises:
            None
        """

        super().__setattr__("__root__", root)
        super().__setattr__("__path__", path)

    def __resolve__(self):
        return __resolve__(self.__root__, self.__path__)

    def __getattr__(self, key_or_index: str | int) -> __data_access_class__ | Callable:  # noqa: F821
        """
        Used for navigating further into the datastructure.  Returns a new
        instance of `class __data_access_class__` or wrapped callable.

        args:
            key_or_index -> str | int: The access item to append to the tracked access pattern.

        returns:
            A deeper representation of the datastructure, wrapped by a new
            instance of `class __data_access_class__`, or in the case that a
            function is called on the wrapped type, a safely wrapped call to
            that function is returns.  This wrapper unconditionally writes
            back the datastructure as some methods are mutating and writing
            back will always be correct behavior.

        raises:
            LookupError
        """
        if key_or_index in ("__root__", "__path__"):
            if not isinstance(key_or_index, str):
                unreachable()
            return super().__getattribute__(key_or_index)

        with self.__root__.__lock__.read_lock():
            res_val: YAMLValue = self.__resolve__()

            if isinstance(res_val, list):
                if isinstance(key_or_index, str):
                    str_index_into_list_exception(key_or_index)
                attr = res_val[key_or_index]
            elif isinstance(res_val, dict):
                if isinstance(key_or_index, int):
                    attr = res_val[key_or_index]
                else:
                    attr = getattr(res_val, key_or_index)
            else:
                raise LookupError(
                    "Cannot access element inside a a type which is not a "
                    "'dict' or 'list'.  Here's what the attempt looks like -- "
                    f"{res_val}: {type(res_val)}[{key_or_index!r}: {type(key_or_index)}]"
                )

            # Just a final sanity check for access
            if callable(attr):

                def wrapper(*args, **kwargs):
                    with self.__root__.__lock__.write_lock():
                        ds = self.__resolve__()
                        try:
                            return getattr(ds, key_or_index)(*args, **kwargs)
                        finally:
                            __common_setattr__(self.__root__, self.__path__, ds)

                return wrapper
            return __data_access_class__(self.__root__, self.__path__ + [key_or_index])

    def __setattr__(self, key_or_index: str | int, value: YAMLValue) -> None:
        """
        In the event that the wrapped datastructure portion is being set, we
        can just directly alter that structure and write it back to file.

        args:
            key_or_index -> str | int: The top level index access we're using
                to write at. There may be some complications if you write
                directly over this object rather than to a member of this
                object. This is considered a defect and better, more
                transparent, alternatives are sought.
            value -> YAMLValue: The final 'thing' write setting to the data
                structure and synchronizing to file.

        returns:
            None

        raises:
            None
        """
        if key_or_index in ("__root__", "__path__"):
            if not isinstance(key_or_index, str):
                # This is basically for `mypy`.  It isn't smart enough to see
                # that only strings could have gotten this far.
                unreachable()
            super().__setattr__(key_or_index, value)
        else:
            with self.__root__.__lock__.write_lock():
                __common_setattr__(self.__root__, self.__path__ + [key_or_index], value)

    def __getitem__(self, key):
        with self.__root__.__lock__.read_lock():
            value = __resolve__(self.__root__, self.__path__)
            if isinstance(value, list):
                if isinstance(key, str):
                    str_index_into_list_exception(key)
                _ = value[key]
            elif isinstance(value, dict):
                _ = value[key]
            else:
                raise LookupError("Cannot index into non-container type.")
            if isinstance(key, slice):
                return value[key]
            return __data_access_class__(self.__root__, self.__path__ + [key])

    def __setitem__(self, key, value):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(self.__root__, self.__path__ + [key], value)

