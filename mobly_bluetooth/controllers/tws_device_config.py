# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Controller configurations for the TWS controller module."""

from __future__ import annotations

from collections.abc import Sequence
import dataclasses
import enum
import json
import logging
from typing import Any

import dacite
from mobly_bluetooth.controllers import bes_device
from mobly_bluetooth.lib import utils

# Supported controller class names as the value of `controller_type`.
_SUPPORTED_CONTROLLER_TYPES = (bes_device.MOBLY_CONTROLLER_CONFIG_NAME,)

# Error messages used in this module.
_DEVICE_EMPTY_CONFIG_MSG = 'Configuration is empty, abort!'
_CONFIG_MISSING_REQUIRED_KEY_MSG = 'Missing required key in config'
_CONFIG_WRONG_TYPE_MSG = 'Wrong type in config'
_CONFIG_INVALID_VALUE_MSG = 'Invalid value in config'


class ConfigError(Exception):
  """The TWS controller configs encounter error."""

  def __init__(
      self, message: str, config: dict[str, Any] | None = None
  ) -> None:
    if config is not None:
      message = f'{message}: {utils.redact_config(config)}'
    super().__init__(message)


def from_dicts(configs: Sequence[dict[str, Any]]) -> list[DeviceConfig]:
  """Create DeviceConfig objects from a list of dict configs.

  Args:
    configs: A list of dicts each representing the configuration of one
      Bluetooth reference device.

  Returns:
    A list of DeviceConfig.

  Raises:
    ConfigError: Invalid controller config is given.
  """
  device_configs = []
  if not configs:
    raise ConfigError(_DEVICE_EMPTY_CONFIG_MSG)

  for config in configs:
    logging.debug('Parsing TWS device config: %s', utils.redact_config(config))
    device_configs.append(DeviceConfig.from_dict(config))

  return device_configs


@enum.unique
class EarType(enum.StrEnum):
  """The type of the ear in a TWS device."""

  LEFT = 'LEFT'
  RIGHT = 'RIGHT'

  @classmethod
  def from_string(cls, ear_type: str) -> EarType:
    """Converts the ear type string to the corresponding EarType."""
    if ear_type.upper() in (cls.LEFT.value, cls.LEFT.value.lower()):
      return cls.LEFT
    elif ear_type.upper() in (cls.RIGHT.value, cls.RIGHT.value.lower()):
      return cls.RIGHT
    else:
      raise ValueError(f'Unsupported ear type: {ear_type}')


@dataclasses.dataclass
class DeviceConfig:
  """Provides configs and default values for TwsDevice.

  TWS stands for True Wireless Stereo. In this context, it refers to a
  Bluetooth device that consists of: left earbud, right earbud, and (optionally)
  case. The components of the TWS device are paired with each other during
  initialization, communicate with each other over Bluetooth, and work as one
  device in the test.

  Attributes:
    controller_type: The controller type of the components of the TWS device.
      The two earbuds are considered as two components, but should be of the
      same controller type.
    left_config: The config of the left earbud. The config format should be
      aligned with the config of the controller type.
    right_config: The config of the right earbud. The config format should be
      aligned with the config of the controller type.
    case_config: The config of the case. The case config is optional depending
      on the controller type. The config format should be aligned with the
      config of the controller type.
    primary_ear: The primary ear of the TWS device which advertises data and
      initiates bonding with the DUT. It can be either left ('LEFT', 'left',
      'Left', 'L', 'l') or right ('RIGHT', 'right', 'Right', 'R', 'r') depending
      on the underlying controller type.
    dimensions: Optional dimensions for the TWS device. These dimensions are
      validated against dimensions specified in the component configs to prevent
      conflicts.
  """

  controller_type: str
  left_config: dict[str, Any]
  right_config: dict[str, Any]
  case_config: dict[str, Any] | None = None
  primary_ear: EarType = EarType.RIGHT
  dimensions: dict[str, Any] = dataclasses.field(default_factory=dict)

  def __post_init__(self):
    if self.controller_type not in _SUPPORTED_CONTROLLER_TYPES:
      raise ConfigError(f'Unsupported controller type: {self.controller_type}')
    self._validate_dimensions()

  def _validate_dimensions(self) -> None:
    """Validates that there are no conflicting dimensions."""
    component_configs = [self.left_config, self.right_config]
    if self.case_config:
      component_configs.append(self.case_config)

    for config in component_configs:
      component_dimensions = config.get('dimensions', {})
      if not isinstance(component_dimensions, dict):
        continue
      for key, value in component_dimensions.items():
        if key in self.dimensions and self.dimensions[key] != value:
          raise ConfigError(
              f'Conflict in dimensions for key "{key}": '
              f'TWS value {self.dimensions[key]}, '
              f'component value {value}'
          )

  def get(self, key: str, default_value: Any = None) -> Any:
    """Gets the value of the given key."""
    if hasattr(self, key):
      return getattr(self, key)
    if key in self.dimensions:
      return self.dimensions[key]
    return default_value

  @classmethod
  def from_dict(cls, config: dict[str, Any]) -> DeviceConfig:
    """Parses controller configs from Mobly runner to DeviceConfig.

    Args:
      config: A dictionary of string parameters.

    Returns:
      DeviceConfig data class.

    Raises:
      ConfigError: Invalid controller config is given.
    """

    # Callable used in dacite.Config.type_hooks to transform the input data
    def _convert_to_dict_if_json(data: Any) -> Any:
      """Converts the input data to a dict if the it is valid JSON string."""
      if isinstance(data, str):
        try:
          return json.loads(data)
        except json.decoder.JSONDecodeError:
          pass
      return data

    type_converters = {
        # Convert JSON strings to dict.
        dict[str, Any]: _convert_to_dict_if_json,
        EarType: EarType.from_string,
    }
    try:
      config = dacite.from_dict(  # pyrefly: ignore[bad-assignment]
          data_class=DeviceConfig,
          data=config,
          config=dacite.Config(type_hooks=type_converters),  # pyrefly: ignore[bad-argument-type]
      )
    except dacite.exceptions.MissingValueError as err:
      raise ConfigError(_CONFIG_MISSING_REQUIRED_KEY_MSG, config) from err
    except dacite.exceptions.WrongTypeError as err:
      raise ConfigError(_CONFIG_WRONG_TYPE_MSG, config) from err
    except ValueError as err:
      raise ConfigError(_CONFIG_INVALID_VALUE_MSG, config) from err

    return config  # pyrefly: ignore[bad-return]
