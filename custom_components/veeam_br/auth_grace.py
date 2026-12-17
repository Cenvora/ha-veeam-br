"""Telling credentials that were changed from a server that is still starting.

While the VBR server restarts (or the domain controller behind it does), its token
endpoint refuses even the right credentials for a few minutes. Asking for the password at
the first refusal would have the user re-enter a password that was right all along, so a
refusal only starts the reauth flow once refusals have gone on for ``AUTH_GRACE``. Until
then it counts as the server being unavailable, and setup and polling retry as usual.

The time of the first refusal is kept in ``hass.data``, not in the entry's runtime data,
because a refused setup is retried by reloading the entry.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import DOMAIN

AUTH_GRACE = timedelta(minutes=15)

_REFUSED_SINCE = f"{DOMAIN}_auth_refused_since"


@callback
def auth_refusal_is_final(hass: HomeAssistant, entry_id: str) -> bool:
    """Record a refusal; True once refusals have gone on for ``AUTH_GRACE``."""
    now = dt_util.utcnow()
    since = hass.data.setdefault(_REFUSED_SINCE, {}).setdefault(entry_id, now)
    return now - since >= AUTH_GRACE


@callback
def auth_accepted(hass: HomeAssistant, entry_id: str) -> None:
    """Forget earlier refusals: the server took the credentials."""
    hass.data.get(_REFUSED_SINCE, {}).pop(entry_id, None)
