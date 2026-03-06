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

VERSION = (0, 1, 0)
__version__ = '.'.join(map(str, VERSION))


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


def __resolve__(root: syncedConfig, path: list[str | int]):  # noqa F821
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


def confirm_is_contextmanager(name: str, cm: object) -> None:
    """
    TODO
    """
    func = getattr(nonmutating_lock, "__enter__")
    if not func:
        raise RuntimeError(f"Argument is not a contextmanager because it lacks the '__enter__()' function.")
    if not isinstance(func Callable[[object], None]):
        raise RuntimeError(
            "Argument is not a permissible contextmanager because the "
            "'__enter__()' attribute is not of type "
            f"'Callable[[object], None]', but is {type(func)!r}"
        )


class contextmanager_wrapper:
    """
    Handle both the None and actual contextmanager cases transparently.
    """

    slots = (
        "lock_func",
        "proxy",
    )

    lock_func: GetLockFunc

    def __init__(self, wrapping: GetLockFunc, proxy: __proxy_type_mixin__) -> None:

        self.lock_func = wrapping
        self.proxy = proxy

    def __enter__(self) -> None:
        proxy = self.proxy
        lock = self.lock_func(proxy.__immutable_state__, SharedStateGuard[proxy.__immutable_state__], proxy.__local_state__)
        if wrapping not None:
            confirm_is_contentmanager(wrapping)
        if lock:
            lock.__enter__()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        proxy = self.proxy
        lock = self.lock_func(proxy.__immutable_state__, SharedStateGuard[proxy.__immutable_state__], proxy.__local_state__)
        if wrapping not None:
            confirm_is_contentmanager(wrapping)
        if lock:
            lock.__exit__(exc_type, exc_value, traceback)


class __proxy_type_mixin__:
    slots = (
        "__immutable_state__",
        "__local_state__",
        "getattr",
        "__getattr_inner__",
        "setattr",
        "__setattr_inner__",
        "getitem",
        "__getitem_inner",
        "setitem",
        "__setitem_inner__",
        "resolve",
        "__resolve_inner__",
        "__nonmutating_lock__",
        "__mutating_lock__",
    )

    __immutable_state__: ImmutableState
    __local_state__: LocalState
    getattr: Callable[[object, Key], Tuple[ImmutableState, SharedState, LocalState]]
    __getattr_inner__: GetFunc
    setattr: Callable[[object, Value], None]
    __setattr_inner__: SetFunc
    getitem: Callable[[object, Key], Tuple[ImmutableState, SharedState, LocalState]]
    __getitem_inner__: GetFunc
    setitem: Callable[[object, Value], None]
    __setattr_inner__: SetFunc
    nonmutating_lock: contextmanager_wrapper
    mutating_lock: contextmanager_wrapper

    def __init__(
        self,
        *,
        immutable_state: ImmutableState,
        shared_state: SharedState,
        local_state: LocalState,
        proxy_getattr: GetFunc,
        proxy_setattr: SetFunc,
        proxy_getitem: GetFunc,
        proxy_setitem: SetFunc,
        proxy_resolve: ResolveFunc,
        get_nonmutating_lock: GetLockFunc, 
        get_mutating_lock: GetLockFunc,
    ) -> None:
        self.nonmutating_lock = contextmanager_wrapper(get_nonmutating_lock, self)
        self.__get_nonmutating_lock__ = get_nonmutating_lock,
        self.mutating_lock = contextmanager_wrapper(get_mutating_lock, self)
        self.__get_mutating_lock__ = get_mutating_lock,
        self.__immutable_state__ = immutable_state
        SharedStateGuard[immutable_state] = shared_state
        self.__local_state__ = local_state
        self.__getattr_inner__ = proxy_getattr
        self.__setattr_inner__ = proxy_setattr
        self.__getitem_inner__ = proxy_getitem
        self.__setitem_inner__ = proxy_setitem
        self.__resolve_inner__ = proxy_resolve

    def get_proxy_init_vals(self) -> Mapping[
        "immutable_state": Any, 
        "shared_state": Any, 
        "local_state": Any,
        "proxy_getattr": GetFunc,
        "proxy_setattr": SetFunc,
        "proxy_getitem": GetFunc,
        "proxy_setitem": SetFunc,
        "proxy_resolve": ResolveFunc,
        "get_nonmutating_lock": Callable[[ImmutableState, SharedState, LocalState], object | None], 
        "get_mutating_lock": Callable[[ImmutableState, SharedState, LocalState], object | None],
    ]:
        return {
            "immutable_state": self.__immutable_state__,                                                             
            "shared_state": SharedStateGuard[self.__immutable_state__],
            "local_state": self.__local_state__,
            "proxy_getattr": self.__getattr_inner__,
            "proxy_setattr": self.__setattr_inner__,
            "proxy_getitem": self.__getitem_inner__,
            "proxy_setitem": self.__setitem_inner__,
            "proxy_resolve": self.__resolve_inner__,
            "get_nonmutating_lock": self.__get_nonmutating_lock__,
            "get_mutating_lock": self.__get_mutating_lock__,
        }

    def getattr(self) -> Any:
        return self.__getattr_inner__(self.__immutable_state__, SharedStateGuard[self.__immutable_state__], self.__local_state__)

    def setattr(self, value: Any) -> None:
        self.__setattr_inner__(self.__immutagle_state__, SharedStateGuard[self.__immutable_state__], self.__local_state__, value)

    def getitem(self) -> Any:
        return self.__getitem_inner__(self.__immutable_state__, SharedStateGuard[self.__immutable_state__], self.__local_state__)

    def setitem(self, value: Any) -> None:
        self.__setitem_inner__(self.__immutable_state__, SharedStateGuard[self.__immutable_state__], self.__local_state__, value)

    def resolve(self) -> Any:
        return self.__resolve_inner__(self.__immutable_state__, SharedStateGuard[self.__immutable_state__], self.__local_state__)

    def __del__(self) -> None:
        del SharedStateGuard[self.__immutable_state__]

from threading import Lock
from readerwriterlock import rwlock

class SharedStateWrapper:
    slots = (
        "state", 
        "__mutex__",
        "__ref_count__",
    )

    state: SharedState
    __mutex__: Lock
    __ref_count__: int

    def __init__(self, state):
        self.state = state
        self.mutex = Lock()
        self.__ref_count__ = 0
    
    def increment_ref_count(self) -> None:
        with self.mutex:
            self.__ref_count__ += 1
 
    def decrement_ref_count(self) -> bool:
        """
        Returns True is safe to delete.
        """
        with self.mutex:
            self.__ref_count__ -= 1
            return self.__ref_count__ == 0
    

__SHARED_STATE_LOCK__: rwlock.RWLockWrite = rwlock.RWLockWrite()
__IMMUTABLE_TO_SHARED_STATE__: dict[ImmutableState, SharedStateWrapper] = {}

class SharedStateGuard:
    
    @staticmethod
    def __getitem__(key: ImmutableState) -> SharedStateWrapper:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_rlock():
            return __IMMUTABLE_TO_SHARED_STATE__[key]

    @staticmethod
    def __contains__(key: ImmutableState) -> bool:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_rlock():
            return key in __IMMUTABLE_TO_SHARED_STATE__

    @staticmethod
    def __delattr__(key: ImmutableState) -> None:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_wlock():
             if __IMMUTABLE_TO_SHARED_STATE__[key].decrement_ref_count():           
                 del __IMMUTABLE_TO_SHARED_STATE__[key]

    @staticmethod
    def __setattr__(key: ImmutableState, value: SharedState) -> None:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_wlock():
            if ImmutableState not in __IMMUTABLE_TO_SHARED_STATE__:
                __IMMUTABLE_TO_SHARED_STATE__[key] = value

            __IMMUTABLE_TO_SHARED_STATE__[key].increment_ref_count()

def __blank_lock__(_a: ImmutableState, _b: SharedState, _c: LocalState) -> None:
    return None


class proxy_type_mixin:
    """
    TODO
    """ 
    __slots__ = ("__internal__")

    __internal__: __proxy_type_mixin__

    def __init__(
        self, 
        immutable_state: Any, 
        shared_state: Any, 
        local_state: Any, 
        proxy_getattr: GetFunc,
        proxy_setattr: SetFunc,
        proxy_getitem: GetFunc,
        proxy_setitem: SetFunc,
        proxy_resolve: ResolveFunc,
        get_nonmutating_lock: Callable[[ImmutableState, SharedState, LocalState], object | None] = __blank_lock__, 
        get_mutating_lock: Callable[[ImmutableState, SharedState, LocalState], object | None] = __blank_lock__,
    ): 
        object.setattr(
            self, 
            "__internal__", 
            __proxy_type_mixin__(
                immutable_state=immutable_state, 
                shared_state=shared_state, 
                local_state=local_state, 
                proxy_getattr=proxy_getattr,
                proxy_setattr=proxy_setattr,
                proxy_getitem=proxy_getitem,
                proxy_setitem=proxy_setitem,
                proxy_resolve=proxy_resolve,
                get_nonmutating_lock=get_nonmutating_lock, 
                get_mutating_lock=get_mutating_lock,
            )
        )

    # def unwrap(self) -> Any:
    #     itl = self.__internal__
    #     with itl.nonmutating_lock():
    #         return deepcopy(itl.get())

    def __call__(self, *args, **kwargs) -> Any:
        itl = getattr(self, "__internal__")
        with itl.mutating_lock():
            return itl.resolve()(*args, **kwargs)

    def __getattribute__(self, key_or_index: Any) -> proxy_type_mixin:  # noqa: F821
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
        try:
            _ = hash(key_or_index)
        except Exception as e:
            raise LookupError("Cannot use mutable type as an accessor.")

        itl = object.__getattribute__(self, "__internal__")
        
        if key_or_index == "__internal__":
            return itl

        with itl.nonmutating_lock():
            res_val: Any = itl.get()
        
            # Use 'str' based accessor which everything supports, but only accepts 'str' type.
            if not isinstance(key_or_index, str):
                raise RuntimeError("Key must be of type 'str'.")
            if not key_or_index:
                raise RuntimeError("Key must not be the empty string.")
            rga: Callable[[object, str], Any] = object.getattr(res_val, "__getattribute__")
            attr = rga(key_or_index)
                
            new_immutable, new_shared, new_local = itl.getattr(key_or_index)
            init_vals = itl.get_proxy_init_vals()
            return proxy_type_mixin(
                immutable_state=new_immutable,
                shared_state=new_shared,
                local_state=new_local,
                proxy_getattr=init_vals["proxy_getattr"],
                proxy_setattr=init_vals["proxy_setattr"],
                proxy_getitem=init_vals["proxy_getitem"],
                proxy_setitem=init_vals["proxy_setitem"],
                proxy_resolve=init_vals["proxy_resolve"],
                get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                get_mutating_lock=init_vals["get_mutating_lock"],
            )

    def __setattr__(self, key_or_index: Key, value: Value) -> None:
        """
        In the event that the wrapped datastructure portion is being set, we
        can just directly alter that structure and write it back to file.

        args:
            key_or_index -> Key: TODO
            value -> Value: TODO

        returns:
            None

        raises:
            None
        """
        with itl.get_mutable_lock():
            if key_or_index == "__internal__":
                super().__setattr__("__internal__", value)
            else:
                itl = self.__internal__
                new_immutable, new_shared, new_local = itl.getattr(key_or_index)
                init_vals = itl.get_proxy_init_vals()
                item = proxy_type_mixin(
                    immutable_state=new_immutable,
                    shared_state=new_shared,
                    local_state=new_local,
                    proxy_getattr=init_vals["proxy_getattr"],
                    proxy_setattr=init_vals["proxy_setattr"],
                    proxy_getitem=init_vals["proxy_getitem"],
                    proxy_setitem=init_vals["proxy_setitem"],
                    get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                    get_mutating_lock=init_vals["get_mutating_lock"],
                )
                new_itl = item.__internal__
                new_itl.setattr(value)

    def __getitem__(self, key: Key) -> proxy_type_mixin:
        itl = self.__internal__
        with itl.nonmutating_lock():
            new_immutable, new_shared, new_local = itl.getitem(key_or_index)
            init_vals = itl.get_proxy_init_vals()
            return proxy_type_mixin(
                immutable_state=new_immutable,
                shared_state=new_shared,
                local_state=new_local,
                proxy_getattr=init_vals["proxy_getattr"],
                proxy_setattr=init_vals["proxy_setattr"],
                proxy_getitem=init_vals["proxy_getitem"],
                proxy_setitem=init_vals["proxy_setitem"],
                get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                get_mutating_lock=init_vals["get_mutating_lock"],
            )

    def __setitem__(self, key: Key, value: Value) -> None:
        itl = self.__internal__
        with itl.mutating_lock():
            new_immutable, new_shared, new_local = itl.getitem(key_or_index)
            init_vals = itl.get_proxy_init_vals()
            item = proxy_type_mixin(
                immutable_state=new_immutable,
                shared_state=new_shared,
                local_state=new_local,
                proxy_getattr=init_vals["proxy_getattr"],
                proxy_setattr=init_vals["proxy_setattr"],
                proxy_getitem=init_vals["proxy_getitem"],
                proxy_setitem=init_vals["proxy_setitem"],
                get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                get_mutating_lock=init_vals["get_mutating_lock"],
            )
            new_itl = item.__internal__
            new_itl.setitem(value)

    def __delitem__(self, key) -> None:
        itl = self.__internal__
        with itl.mutating_lock():
            bare = itl.resolve()
            del bare[key]
            itl.setitem(bare)










class syncedConfig:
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

    def __delitem__(self, key):
        with self.__root__.__lock__.write_lock():
            content = __load_file__(self.__root__)
            target = resolve_lookup(content, deepcopy(self.__path__))
            del target[key]
            __write_file__(self.__root__, content)

    def __missing__(self, key):
        pass

    def __iter__(self):
        with self.__root__.__lock__.read_lock():
            value = self.__resolve__()
            if not isinstance(value, (list, dict)):
                raise TypeError("Object is not iterable.")
            return iter(value)

    def __len__(self):
        with self.__root__.__lock__.read_lock():
            return len(self.__resolve__())

    def __repr__(self):
        with self.__root__.__lock__.read_lock():
            return repr(self.__resolve__())

    def __str__(self):
        with self.__root__.__lock__.read_lock():
            return str(self.__resolve__())

    def __bool__(self):
        with self.__root__.__lock__.read_lock():
            return bool(self.__resolve__())

    def __int__(self):
        with self.__root__.__lock__.read_lock():
            return int(self.__resolve__())

    def __float__(self):
        with self.__root__.__lock__.read_lock():
            return float(self.__resolve__())

    def __eq__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() == other

    def __ne__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() != other

    def __lt__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() < other

    def __le__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() <= other

    def __gt__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() > other

    def __ge__(self, other):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__() >= other

    def __contains__(self, item):
        with self.__root__.__lock__.read_lock():
            return item in self.__resolve__()

    def __add__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.add(self.__resolve__(), other)

    def __sub__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.sub(self.__resolve__(), other)

    def __mul__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.mul(self.__resolve__(), other)

    def __matmul__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.matmul(self.__resolve__(), other)

    def __truediv__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.truediv(self.__resolve__(), other)

    def __floordiv__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.floordiv(self.__resolve__(), other)

    def __mod__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.mod(self.__resolve__(), other)

    def __divmod__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.divmod(self.__resolve__(), other)

    def __pow__(self, other, modulo=None):
        with self.__root__.__lock__.read_lock():
            if modulo is not None:
                return pow(self.__resolve__(), other, modulo)
            else:
                return self.__resolve__() ** other

    def __lshift__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.lshift(self.__resolve__(), other)

    def __rshift__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.rshift(self.__resolve__(), other)

    def __and__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.and_(self.__resolve__(), other)

    def __xor__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.xor(self.__resolve__(), other)

    def __or__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.or_(self.__resolve__(), other)

    def __radd__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.add(other, self.__resolve__())

    def __rsub__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.sub(other, self.__resolve__())

    def __rmul__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.mul(other, self.__resolve__())

    def __rmatmul__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.matmul(other, self.__resolve__())

    def __rtruediv__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.truediv(other, self.__resolve__())

    def __rfloordiv__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.floordiv(other, self.__resolve__())

    def __rmod__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.mod(other, self.__resolve__())

    def __rdivmod__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.divmod(other, self.__resolve__())

    def __rpow__(self, other, modulo=None):
        with self.__root__.__lock__.read_lock():
            if modulo is not None:
                return pow(other, self.__resolve__(), modulo)
            return other ** self.__resolve__()

    def __rlshift__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.lshift(other, self.__resolve__())

    def __rrshift__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.rshift(other, self.__resolve__())

    def __rand__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.and_(other, self.__resolve__())

    def __rxor__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.xor(other, self.__resolve__())

    def __ror__(self, other):
        with self.__root__.__lock__.read_lock():
            return operator.or_(other, self.__resolve__())

    def __iadd__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                self.__resolve__() + other,
            )
            return self

    def __isub__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                self.__resolve__() - other,
            )
            return self

    def __imul__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                self.__resolve__() * other,
            )
            return self

    def __imatmul__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.matmul(self.__resolve__(), other),
            )
            return self

    def __itruediv__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.truediv(self.__resolve__(), other),
            )
            return self

    def __ifloordiv__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.floordiv(self.__resolve__(), other),
            )
            return self

    def __imod__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.mod(self.__resolve__(), other),
            )
            return self

    def __ipow__(self, other, modulo=None):
        with self.__root__.__lock__.write_lock():
            if modulo is not None:
                __common_setattr__(
                    self.__root__,
                    self.__path__,
                    pow(self.__resolve__(), other, modulo),
                )
            else:
                __common_setattr__(
                    self.__root__,
                    self.__path__,
                    self.__resolve__() ** other,
                )
            return self

    def __ilshift__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.lshift(self.__resolve__(), other),
            )
            return self

    def __irshift__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.rshift(self.__resolve__(), other),
            )
            return self

    def __iand__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.and_(self.__resolve__(), other),
            )
            return self

    def __ixor__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.xor(self.__resolve__(), other),
            )
            return self

    def __ior__(self, other):
        with self.__root__.__lock__.write_lock():
            __common_setattr__(
                self.__root__,
                self.__path__,
                operator.or_(self.__resolve__(), other),
            )
            return self

    def __neg__(self):
        with self.__root__.__lock__.read_lock():
            return operator.neg(self.__resolve__())

    def __pos__(self):
        with self.__root__.__lock__.read_lock():
            return operator.pos(self.__resolve__())

    def __abs__(self):
        with self.__root__.__lock__.read_lock():
            return operator.abs(self.__resolve__())

    def __invert__(self):
        with self.__root__.__lock__.read_lock():
            return operator.invert(self.__resolve__())

    def __index__(self):
        with self.__root__.__lock__.read_lock():
            return self.__resolve__().__index__()

    def __round__(self, ndigits=0):
        with self.__root__.__lock__.read_lock():
            return round(self.__resolve__(), ndigits)

    def __trunc__(self):
        with self.__root__.__lock__.read_lock():
            return math.trunc(self.__resolve__())

    def __floor__(self):
        with self.__root__.__lock__.read_lock():
            return math.floor(self.__resolve__())

    def __ceil__(self):
        with self.__root__.__lock__.read_lock():
            return math.ceil(self.__resolve__())

    __hash__ = None
