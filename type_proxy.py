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
from typing import Any, Callable, Never, TypeAlias
import os

from filelock import ReadWriteLock
from ruamel.yaml import YAML

from .utility import get_caller_stack


ImmutableState: TypeAlias = Any
SharedState: TypeAlias = Any | None
LocalState: TypeAlias = Any
Key: TypeAlias = Any
Value: TypeAlias = Any

GetFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState, Key], Tuple[ImmutableState, SharedState, LocalState]]
SetFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState, Value], None]
ResolveFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState], Value]
GetLockFunc: TypeAlias = Callable[[ImmutableState, SharedState, LocalState], object | None]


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

    def __init__(self, wrapping: GetLockFunc, proxy: __TypeProxyMixin__) -> None:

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


class __TypeProxyMixin__:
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
        "__source__",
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
        __source__: str | None=None,
    ) -> None:
        self.nonmutating_lock = contextmanager_wrapper(get_nonmutating_lock, self)
        self.__get_nonmutating_lock__ = get_nonmutating_lock,
        self.mutating_lock = contextmanager_wrapper(get_mutating_lock, self)
        self.__get_mutating_lock__ = get_mutating_lock,
        if isinstance(source, str):
            self.__source__=__source__
        elif source is None:
            self.__source__=get_caller_stack()[2]
        else:
            raise RuntimeError("Contract violation!")

        self.__immutable_state__ = immutable_state
        SharedStateGuard.set(
            creation_location=self.__source__, 
            unqiue_basis=self.__immutable_state__, 
            shared_state=shared_state
        )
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
        "__source__": str,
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
            "__source__": self.__source__,
        }

    def getattr(self) -> Any:
        return self.__getattr_inner__(self.__immutable_state__, SharedStateGuard(self.source, self.__immutable_state__), self.__local_state__)

    def setattr(self, value: Any) -> None:
        self.__setattr_inner__(self.__immutagle_state__, SharedStateGuard(self.source, self.__immutable_state__), self.__local_state__, value)

    def getitem(self) -> Any:
        return self.__getitem_inner__(self.__immutable_state__, SharedStateGuard(self.__source__, self.__immutable_state__), self.__local_state__)

    def setitem(self, value: Any) -> None:
        self.__setitem_inner__(self.__immutable_state__, SharedStateGuard(self.__source__, self.__immutable_state__), self.__local_state__, value)

    def resolve(self) -> Any:
        return self.__resolve_inner__(self.__immutable_state__, SharedStateGuard(self.__source__, self.__immutable_state__), self.__local_state__)

    def __del__(self) -> None:
        SharedStateGuard.del(self.__source__, self.__immutable_state__)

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
__IMMUTABLE_TO_SHARED_STATE__: Dict[Tuple[str, ImmutableState], SharedStateWrapper] = {}

class SharedStateGuard:
    
    @staticmethod
    def get(partial_key_source; str, partial_key_state: ImmutableState) -> SharedStateWrapper:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_rlock():
            return __IMMUTABLE_TO_SHARED_STATE__[tuple(partial_key_source, partial_key_state)]

    @staticmethod
    def contains(partial_key_source; str, partial_key_state: ImmutableState) -> bool:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_rlock():
            return tuple(partial_key_source, partial_key_state) in __IMMUTABLE_TO_SHARED_STATE__

    @staticmethod
    def delattr(partial_key_source; str, partial_key_state: ImmutableState) -> None:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_wlock():
            key = tuple(partial_key_source, partial_key_state)
            if __IMMUTABLE_TO_SHARED_STATE__[key].decrement_ref_count():           
                 del __IMMUTABLE_TO_SHARED_STATE__[key]

    @staticmethod
    def set(partial_key_source; str, partial_key_state: ImmutableState, value: SharedState) -> None:
        global __SHARED_STATE_LOCK__, __IMMUTABLE_TO_SHARED_STATE__
        with __SHARED_STATE_LOCK__.gen_wlock():
            key = tuple(partial_key_source, partial_key_state)
            if key not in __IMMUTABLE_TO_SHARED_STATE__:
                __IMMUTABLE_TO_SHARED_STATE__[key] = value

            __IMMUTABLE_TO_SHARED_STATE__[key].increment_ref_count()

def __blank_lock__(_a: ImmutableState, _b: SharedState, _c: LocalState) -> None:
    return None


class TypeProxyMixin:
    """
    TODO
    """ 
    __slots__ = ("__internal__")

    __internal__: __TypeProxyMixin__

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
        get_nonmutating_lock: GetLockFunc = __blank_lock__, 
        get_mutating_lock: GetLockFunc = __blank_lock__,
        __source__: str | None = None,
    ): 
        object.setattr(
            self, 
            "__internal__", 
            __TypeProxyMixin__(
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
                __source__=__source__,
            )
        )

    def __call__(self, *args, **kwargs) -> Any:
        itl = getattr(self, "__internal__")
        with itl.mutating_lock():
            return itl.resolve()(*args, **kwargs)

    def __getattribute__(self, key_or_index: Any) -> TypeProxyMixin:  # noqa: F821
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
            return TypeProxyMixin(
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
                __source__=init_vals["__source__"],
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
                item = TypeProxyMixin(
                    immutable_state=new_immutable,
                    shared_state=new_shared,
                    local_state=new_local,
                    proxy_getattr=init_vals["proxy_getattr"],
                    proxy_setattr=init_vals["proxy_setattr"],
                    proxy_getitem=init_vals["proxy_getitem"],
                    proxy_setitem=init_vals["proxy_setitem"],
                    get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                    get_mutating_lock=init_vals["get_mutating_lock"],
                    __source__=init_vals["__source__"],
                )
                new_itl = item.__internal__
                new_itl.setattr(value)

    def __getitem__(self, key: Key) -> TypeProxyMixin:
        itl = self.__internal__
        with itl.nonmutating_lock():
            new_immutable, new_shared, new_local = itl.getitem(key_or_index)
            init_vals = itl.get_proxy_init_vals()
            return TypeProxyMixin(
                immutable_state=new_immutable,
                shared_state=new_shared,
                local_state=new_local,
                proxy_getattr=init_vals["proxy_getattr"],
                proxy_setattr=init_vals["proxy_setattr"],
                proxy_getitem=init_vals["proxy_getitem"],
                proxy_setitem=init_vals["proxy_setitem"],
                get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                get_mutating_lock=init_vals["get_mutating_lock"],
                __source__=init_vals["__source__"],
            )

    def __setitem__(self, key: Key, value: Value) -> None:
        itl = self.__internal__
        with itl.mutating_lock():
            new_immutable, new_shared, new_local = itl.getitem(key_or_index)
            init_vals = itl.get_proxy_init_vals()
            item = TypeProxyMixin(
                immutable_state=new_immutable,
                shared_state=new_shared,
                local_state=new_local,
                proxy_getattr=init_vals["proxy_getattr"],
                proxy_setattr=init_vals["proxy_setattr"],
                proxy_getitem=init_vals["proxy_getitem"],
                proxy_setitem=init_vals["proxy_setitem"],
                get_nonmutating_lock=init_vals["get_nonmutating_lock"],
                get_mutating_lock=init_vals["get_mutating_lock"],
                __source__=init_vals["__source__"]
            )
            new_itl = item.__internal__
            new_itl.setitem(value)

    def __delitem__(self, key) -> None:
        itl = self.__internal__
        with itl.mutating_lock():
            bare = itl.resolve()
            del bare[key]
            itl.setitem(bare)

