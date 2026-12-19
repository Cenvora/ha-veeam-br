"""The integration's view of veeam-br 1.x.

veeam-br's raw calls (``call_raw``) answer with plain dicts keyed by the wire's camelCase
names and raise on an error status. They skip the SDK's Pydantic models, which declare only
each base type's fields, where this adapter reads every subtype field the server sends.
The coordinator and the platforms were written against the 0.x generated models: snake_case
attributes, an ``UNSET`` sentinel for absent fields, parsed timestamps and an Error model
returned rather than raised. This module keeps that shape so the rest of the integration
reads the same, and nothing here imports per-version packages: one SDK serves every API
revision.
"""

from __future__ import annotations

import datetime as dt
import enum
import functools
import re
from collections.abc import Iterator
from typing import Any
from uuid import UUID

from veeam_br import (
    KNOWN_VERSIONS,
    ApiError,
    AuthError,
    SessionError,
    TransportError,
    VeeamClient,
    VeeamError,
)

from .const import operation_available

__all__ = [
    "KNOWN_VERSIONS",
    "UNSET",
    "Unset",
    "AuthError",
    "Error",
    "Model",
    "SdkClient",
    "SessionError",
    "TransportError",
    "VeeamError",
    "extra_fields",
    "operation_available",
    "spec",
]


class Unset:
    """A field the server left out or sent as null. Falsy, like 0.x's ``Unset``."""

    _instance: Unset | None = None

    def __new__(cls) -> Unset:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = Unset()

_SPLIT = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DATETIME = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?)(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$"
)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@functools.cache
def snake(name: str) -> str:
    """The 0.x attribute name for a wire key.

    ``lastRun`` becomes ``last_run`` and ``lagMB`` becomes ``lag_mb``.
    """
    return _SPLIT.sub("_", name).replace("-", "_").lower()


def camel(name: str) -> str:
    """The wire key for a snake_case name: ``repository_ids`` -> ``repositoryIds``."""
    head, *rest = name.rstrip("_").split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _parse_time(text: str) -> Any:
    """A timestamp string as a datetime (or a date), as 0.x parsed them; else the string."""
    match = _DATETIME.match(text)
    if match:
        base, fraction, zone = match.groups()
        iso = base.replace(" ", "T")
        if fraction:
            iso += "." + fraction[:6].ljust(6, "0")  # .NET sends 7 digits
        if zone:
            iso += "+00:00" if zone == "Z" else zone
        try:
            return dt.datetime.fromisoformat(iso)
        except ValueError:
            return text
    if _DATE.match(text):
        try:
            return dt.date.fromisoformat(text)
        except ValueError:
            return text
    return text


def wrap(value: Any) -> Any:
    """Turn a decoded JSON value into what the 0.x models gave: objects, datetimes, UNSET."""
    if value is None:
        return UNSET
    if isinstance(value, dict):
        return Model(value)
    if isinstance(value, list):
        return [wrap(item) for item in value]
    if isinstance(value, str):
        return _parse_time(value) if value[:1].isdigit() else value
    return value


class Model:
    """Attribute access to one JSON object.

    ``obj.last_run`` reads ``lastRun``; ``obj.type_`` reads ``type``. A key the server left out
    reads as ``UNSET``, as an unset field did in 0.x, except ``error_code``: only an
    :class:`Error` has one, and the platforms test for it with ``hasattr``.
    """

    __slots__ = ("_index", "_raw")

    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw
        self._index = {snake(key): key for key in raw}

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        key = self._index.get(name.rstrip("_"))
        if key is None:
            if name == "error_code":
                raise AttributeError(name)
            return UNSET
        return wrap(self._raw[key])

    @property
    def additional_properties(self) -> dict[str, Any]:
        """The raw object. 0.x put only undeclared keys here; 1.x declares nothing at runtime,
        so callers that copy extras skip keys they already parsed (see :func:`extra_fields`)."""
        return self._raw

    def to_dict(self) -> dict[str, Any]:
        """The object as the server sent it, camelCase keys and all."""
        return self._raw

    def __iter__(self) -> Iterator[str]:
        return iter(self._index)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Model) and other._raw == self._raw

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"Model({self._raw!r})"


class Error:
    """An error status, returned rather than raised, as 0.x's Error model was.

    ``additional_properties["status"]`` holds the HTTP status, which is where the coordinator
    and the buttons look for a 403 or a 404. Any other attribute is missing, so code that
    reads ``result.data`` with a default sees no data.
    """

    def __init__(self, err: ApiError) -> None:
        self.message = str(err)
        self.error_code = err.code or None
        self.additional_properties = {"status": err.status}

    def to_dict(self) -> dict[str, Any]:
        return {"errorCode": self.error_code, "message": self.message, **self.additional_properties}

    def __repr__(self) -> str:
        return (
            f"Error({self.additional_properties['status']}, {self.error_code!r}, {self.message!r})"
        )


def extra_fields(obj: Any, parsed: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Scalar wire fields of ``obj`` that ``parsed`` has under neither spelling.

    Feeds the "anything Veeam adds later reaches diagnostics" loops without duplicating
    fields the coordinator already parsed under their snake_case names.
    """
    extras = getattr(obj, "additional_properties", None)
    if not isinstance(extras, dict):
        return
    for key, value in extras.items():
        if key in parsed or snake(key) in parsed or isinstance(value, (dict, list)):
            continue
        yield key, value


def spec(**fields: Any) -> dict[str, Any]:
    """A request body from snake_case fields: ``spec(repository_ids=[...])``."""
    return {camel(name): value for name, value in fields.items() if value is not UNSET}


def _to_wire(value: Any) -> Any:
    """Make an argument JSON-ready: enums by value, UUIDs and timestamps as strings."""
    if value is None or value is UNSET:
        return None
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, Model):
        return value.to_dict()
    if isinstance(value, dict):
        return {key: _to_wire(item) for key, item in value.items() if item is not UNSET}
    if isinstance(value, (list, tuple, set)):
        return [_to_wire(item) for item in value]
    return value


# veeam-br's own per-response cap (its default); 0 lifts it
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class _Namespace:
    """``client.api("jobs").start_job`` names the operation, as 0.x's modules did."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, operation: str) -> str:
        if operation.startswith("__"):
            raise AttributeError(operation)
        return operation


class SdkClient:
    """One VBR session, created by :meth:`connect`.

    ``call(operation, **kwargs)`` returns :class:`Model` objects (or a list of them) and an
    :class:`Error` for an error status. Transport, authentication and session failures still
    raise: :class:`AuthError`, :class:`SessionError` or another :class:`VeeamError`.
    """

    def __init__(
        self,
        *,
        base_url: str,
        username: str,
        password: str,
        api_version: str,
        verify_tls: bool,
        timeout: float,
        follow_redirects: bool = False,
        unlimited_response: bool = False,
    ) -> None:
        self._base_url = base_url
        self._username = username
        self._password = password
        self.api_version = api_version
        self._verify_tls = verify_tls
        self._timeout = timeout
        self._follow_redirects = follow_redirects
        self._unlimited_response = unlimited_response
        self._client: VeeamClient | None = None

    async def connect(self) -> None:
        client = VeeamClient(
            self._base_url,
            self._username,
            self._password,
            api_version=self.api_version,
            verify_ssl=self._verify_tls,
            timeout=self._timeout,
            follow_redirects=self._follow_redirects,
            max_response_bytes=0 if self._unlimited_response else MAX_RESPONSE_BYTES,
        )
        await client.connect()
        self._client = client

    def api(self, namespace: str) -> Any:
        return _Namespace(namespace)

    async def call(self, operation: str, **kwargs: Any) -> Any:
        if self._client is None:
            raise RuntimeError("SdkClient.call before connect")
        params = {
            name: _to_wire(value)
            for name, value in kwargs.items()
            if name != "body" and value is not None and value is not UNSET
        }
        body = _to_wire(kwargs.get("body"))
        try:
            result = await self._client.call_raw(operation, params or None, body)
        except ApiError as err:
            return Error(err)
        return wrap(result)

    async def close(self) -> None:
        """Log out. Never raises: it runs on unload and after a failed setup."""
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await client.logout()
        except Exception:  # noqa: BLE001 - the session is gone either way
            return
