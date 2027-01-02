"""Constants for integration_keba_rest_api."""

from logging import Logger, getLogger

LOGGER: Logger = getLogger(__package__)

DOMAIN = "integration_keba_rest_api"
CONF_EXPERT_SETTINGS = "expert_settings"
DEFAULT_PROTOCOL = "https"
DEFAULT_PORT = 8443
ATTRIBUTION = "Data provided by http://jsonplaceholder.typicode.com/"
