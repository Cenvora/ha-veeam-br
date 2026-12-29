"""Config flow for Veeam Backup & Replication integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector

from .api_version import async_resolve_api_version
from .const import (
    API_VERSIONS,
    AUTO_API_VERSION,
    CONF_API_VERSION,
    CONF_FOLLOW_REDIRECTS,
    CONF_UNLIMITED_RESPONSE,
    CONF_VERIFY_SSL,
    CONNECT_TIMEOUT,
    DEFAULT_API_VERSION,
    DEFAULT_FOLLOW_REDIRECTS,
    DEFAULT_PORT,
    DEFAULT_UNLIMITED_RESPONSE,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    REQUEST_TIMEOUT,
    client_guards,
)
from .sdk import SdkClient

_LOGGER = logging.getLogger(__name__)

# Declared as a password so the frontend masks it and password managers treat it as one
PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class WrongPortError(ConnectionError):
    """The configured port did not answer, but another REST API port did.

    Carries the port that answered so the form can name it.
    """

    def __init__(self, port: int) -> None:
        super().__init__(f"The REST API answered on port {port}, not the configured port")
        self.port = port


def _unique_id(data: dict[str, Any]) -> str:
    """Entry unique ID: host and port, as it has always been."""
    return f"{data[CONF_HOST]}:{data[CONF_PORT]}"


def _get_api_version_selector_config(
    preferred_version: str | None = None,
) -> tuple[list[str], str]:
    """Get API version options and default for selector.

    AUTO_API_VERSION leads the list and is the default, so the common case is not asking
    the user to know which revision their server speaks.
    """
    api_version_options = [AUTO_API_VERSION, *API_VERSIONS.keys()]

    if preferred_version and preferred_version in api_version_options:
        return api_version_options, preferred_version

    return api_version_options, AUTO_API_VERSION


async def async_find_working_port(
    hass: HomeAssistant, data: dict[str, Any], configured_port: int
) -> int | None:
    """Return another port the REST API answers on, or None.

    Veeam B&R 13.1 moved the REST API to 443 and will eventually drop 9419, so "cannot
    connect" is now quite often the wrong port rather than a wrong host or a firewall. Worth
    one extra probe to be able to say which.
    """
    try:
        # Guarded with the probe itself: this runs inside validate_input's failure handler,
        # so anything escaping here would replace the real connection error with "unknown"
        from veeam_br.discovery import DEFAULT_PORTS, detect_rest_api

        others = [port for port in DEFAULT_PORTS if port != configured_port]
        if not others:
            return None

        verify_ssl = data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
        endpoint = await detect_rest_api(
            data[CONF_HOST],
            ports=others,
            verify_tls=bool(verify_ssl),
            timeout=REQUEST_TIMEOUT,
        )
    except Exception as err:  # noqa: BLE001 - a failed probe just means no advice to give
        _LOGGER.debug("Port probe failed: %s", err)
        return None

    return endpoint.port if endpoint else None


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate the user input allows us to connect.

    A stored "auto" is resolved here only to test the connection — it is deliberately not
    written back. Keeping the sentinel means every setup re-resolves it, so a server upgrade or
    a newer veeam-br moves the entry onto the newer revision on its own.

    Raises PermissionError (veeam_br.AuthError) for refused credentials, WrongPortError
    when another port answers, and ConnectionError for anything else unreachable.
    """
    verify_ssl = data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            api_version = await async_resolve_api_version(hass, data)
            if api_version not in API_VERSIONS:
                raise ConnectionError(f"API version {api_version} is not supported")

            vc = SdkClient(
                base_url=f"https://{data[CONF_HOST]}:{data[CONF_PORT]}",
                username=data[CONF_USERNAME],
                password=data[CONF_PASSWORD],
                api_version=api_version,
                verify_tls=bool(verify_ssl),
                timeout=REQUEST_TIMEOUT,
                **client_guards(data),
            )
            try:
                await vc.connect()
            finally:
                await vc.close()
    except PermissionError:
        raise
    except Exception as err:
        working_port = await async_find_working_port(hass, data, data[CONF_PORT])
        if working_port is not None:
            _LOGGER.warning(
                "Could not reach the Veeam REST API on %s:%s, but it answered on port %s",
                data[CONF_HOST],
                data[CONF_PORT],
                working_port,
            )
            raise WrongPortError(working_port) from err
        raise ConnectionError(f"Failed to connect: {err}") from err

    return {"title": f"Veeam B&R ({data[CONF_HOST]})"}


class VeeamBRConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Veeam Backup & Replication."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "VeeamBROptionsFlow":
        return VeeamBROptionsFlow()

    def _abort_if_host_configured(self, host: str, ignore_entry_id: str | None = None) -> None:
        """Refuse a second entry for a server that is already set up on another port.

        13.1 answers on both 443 and 9419, and the unique ID includes the port, so the same
        server could be added twice — creating every entity twice on shared devices, the
        second set with a _2 suffix.
        """
        for entry in self._async_current_entries(include_ignore=False):
            if entry.entry_id == ignore_entry_id:
                continue
            if str(entry.data.get(CONF_HOST, "")).lower() == host.lower():
                raise AbortFlow("already_configured")

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of the integration."""
        errors: dict[str, str] = {}
        wrong_port: int | None = None
        reconf_entry = self._get_reconfigure_entry()
        guards = client_guards(reconf_entry.data, reconf_entry.options)

        if user_input is not None:
            # Merge with existing config data
            data = {
                **reconf_entry.data,
                CONF_HOST: user_input[CONF_HOST],
                CONF_PORT: user_input[CONF_PORT],
                CONF_USERNAME: user_input[CONF_USERNAME],
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_VERIFY_SSL: user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                CONF_FOLLOW_REDIRECTS: user_input.get(
                    CONF_FOLLOW_REDIRECTS, DEFAULT_FOLLOW_REDIRECTS
                ),
                CONF_UNLIMITED_RESPONSE: user_input.get(
                    CONF_UNLIMITED_RESPONSE, DEFAULT_UNLIMITED_RESPONSE
                ),
            }

            # The unique ID follows host and port, so moving an entry to 443 or to a new
            # address keeps it in step — and must not collide with another entry
            new_unique_id = _unique_id(data)
            if new_unique_id != reconf_entry.unique_id:
                await self.async_set_unique_id(new_unique_id)
                self._abort_if_unique_id_configured()
            self._abort_if_host_configured(data[CONF_HOST], reconf_entry.entry_id)

            try:
                await validate_input(self.hass, data)
            except PermissionError:
                errors["base"] = "invalid_auth"
            except WrongPortError as err:
                # Subclasses ConnectionError, so it has to be caught before it
                errors["base"] = "wrong_port"
                wrong_port = err.port
            except ConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception during reconfigure")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    reconf_entry,
                    unique_id=new_unique_id,
                    data=data,
                    # Options win over data, so a stale option would hide what was just chosen
                    options={
                        key: value
                        for key, value in reconf_entry.options.items()
                        if key not in (CONF_FOLLOW_REDIRECTS, CONF_UNLIMITED_RESPONSE)
                    },
                    reason="reconfigure_successful",
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_HOST, default=reconf_entry.data.get(CONF_HOST)
                    ): cv.string,
                    probatio.Required(
                        CONF_PORT, default=reconf_entry.data.get(CONF_PORT, DEFAULT_PORT)
                    ): cv.port,
                    probatio.Required(
                        CONF_USERNAME, default=reconf_entry.data.get(CONF_USERNAME)
                    ): cv.string,
                    probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                    probatio.Optional(
                        CONF_VERIFY_SSL,
                        default=reconf_entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                    ): cv.boolean,
                    probatio.Optional(
                        CONF_FOLLOW_REDIRECTS,
                        default=guards["follow_redirects"],
                    ): cv.boolean,
                    probatio.Optional(
                        CONF_UNLIMITED_RESPONSE,
                        default=guards["unlimited_response"],
                    ): cv.boolean,
                }
            ),
            errors=errors,
            description_placeholders={
                "host": str(reconf_entry.data.get(CONF_HOST) or ""),
                "wrong_port": str(wrong_port or ""),
            },
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle reauth upon API authentication error."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauth dialog."""
        errors: dict[str, str] = {}
        wrong_port: int | None = None
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            # Merge with existing config data
            data = {
                **reauth_entry.data,
                CONF_USERNAME: user_input[CONF_USERNAME],
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }

            try:
                await validate_input(self.hass, data)
            except PermissionError:
                errors["base"] = "invalid_auth"
            except WrongPortError as err:
                # Subclasses ConnectionError, so it has to be caught before it
                errors["base"] = "wrong_port"
                wrong_port = err.port
            except ConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception during reauth")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data=data,
                    reason="reauth_successful",
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_USERNAME, default=reauth_entry.data.get(CONF_USERNAME)
                    ): cv.string,
                    probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders={
                "host": reauth_entry.data[CONF_HOST],
                "wrong_port": str(wrong_port or ""),
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        wrong_port: int | None = None

        if user_input is not None:
            await self.async_set_unique_id(_unique_id(user_input))
            self._abort_if_unique_id_configured()
            self._abort_if_host_configured(user_input[CONF_HOST])

            try:
                info = await validate_input(self.hass, user_input)
            except PermissionError:
                errors["base"] = "invalid_auth"
            except WrongPortError as err:
                # Subclasses ConnectionError, so it has to be caught before it
                errors["base"] = "wrong_port"
                wrong_port = err.port
            except ConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(title=info["title"], data=user_input)

        api_version_options, api_version_default = _get_api_version_selector_config(
            user_input.get(CONF_API_VERSION) if user_input else None
        )

        # Preserve user input on validation failure (except password for security)
        host_default = user_input[CONF_HOST] if user_input else probatio.UNDEFINED
        port_default = user_input.get(CONF_PORT, DEFAULT_PORT) if user_input else DEFAULT_PORT
        username_default = user_input[CONF_USERNAME] if user_input else probatio.UNDEFINED
        verify_ssl_default = (
            user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
            if user_input
            else DEFAULT_VERIFY_SSL
        )

        guards = client_guards(user_input or {})

        data_schema = probatio.Schema(
            {
                probatio.Required(CONF_HOST, default=host_default): cv.string,
                probatio.Required(CONF_PORT, default=port_default): cv.port,
                probatio.Required(CONF_USERNAME, default=username_default): cv.string,
                probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                probatio.Optional(CONF_VERIFY_SSL, default=verify_ssl_default): cv.boolean,
                probatio.Optional(
                    CONF_FOLLOW_REDIRECTS, default=guards["follow_redirects"]
                ): cv.boolean,
                probatio.Optional(
                    CONF_UNLIMITED_RESPONSE, default=guards["unlimited_response"]
                ): cv.boolean,
                probatio.Optional(
                    CONF_API_VERSION, default=api_version_default
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=api_version_options,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_API_VERSION,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"wrong_port": str(wrong_port or "")},
        )


class VeeamBROptionsFlow(OptionsFlowWithReload):
    """Handle options flow for Veeam Backup & Replication integration.

    OptionsFlowWithReload reloads the entry once the options are saved, which replaces the
    update listener that also fired — and reloaded a second time — after every reauth and
    reconfigure.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        wrong_port: int | None = None

        if user_input is not None:
            test_data = {**self.config_entry.data, **user_input}

            try:
                await validate_input(self.hass, test_data)
            except PermissionError:
                errors["base"] = "invalid_auth"
            except WrongPortError as err:
                # Subclasses ConnectionError, so it has to be caught before it
                errors["base"] = "wrong_port"
                wrong_port = err.port
            except ConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception validating options")
                errors["base"] = "unknown"
            else:
                # Stored verbatim, including "auto": the point of auto is that it is
                # re-resolved on every setup rather than frozen at the moment it was chosen
                return self.async_create_entry(title="", data=user_input)

        api_version_options = [AUTO_API_VERSION, *API_VERSIONS.keys()]

        current_api_version = self.config_entry.options.get(
            CONF_API_VERSION,
            self.config_entry.data.get(CONF_API_VERSION, DEFAULT_API_VERSION),
        )

        if current_api_version not in api_version_options:
            _LOGGER.warning(
                "Stored API version %s is invalid, falling back to default",
                current_api_version,
            )
            current_api_version = DEFAULT_API_VERSION

        guards = client_guards(self.config_entry.data, self.config_entry.options)

        options_schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_API_VERSION, default=current_api_version
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=api_version_options,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_API_VERSION,
                    )
                ),
                probatio.Optional(
                    CONF_FOLLOW_REDIRECTS, default=guards["follow_redirects"]
                ): cv.boolean,
                probatio.Optional(
                    CONF_UNLIMITED_RESPONSE, default=guards["unlimited_response"]
                ): cv.boolean,
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=options_schema,
            errors=errors,
            description_placeholders={"wrong_port": str(wrong_port or "")},
        )
