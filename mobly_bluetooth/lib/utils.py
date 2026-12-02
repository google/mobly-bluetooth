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

"""Common utils used in Mobly Bluetooth reference devices."""

import base64
from collections.abc import Mapping
import json
import re
from typing import Any

_VALID_ADDRESS_PATTERN = re.compile('([0-9A-Fa-f]{2}:){5}([0-9A-Fa-f]{2})')
_RAW_ADDRESS_PATTERN = re.compile('^[0-9A-Fa-f]{12}$')
_ONE_BYTE_PATTERN = re.compile('[0-9A-Fa-f]{2}')
_RAW_MODEL_ID_PATTERN = re.compile(r'^[0-9A-Fa-f]{6}$')
_REDACTED_VALUE = '<redacted>'
_MAX_DETAILED_KEY_MISMATCH_BYTES = 4


def is_valid_address(address: str) -> bool:
  """Returns True if the given address is a valid Bluetooth Device Address."""
  return _VALID_ADDRESS_PATTERN.fullmatch(address) is not None


def lsb_addr_to_bd_addr(lsb_address: str) -> str:
  """Converts the address from LSB order to Bluetooth device address.

  The BES board logs Bluetooth address information in LSB order without colons,
  this method converts the format to Bluetooth Device Address (BD_ADDR) format.

  Example: EEFF33221100 => 00:11:22:33:FF:EE

  Args:
    lsb_address: The address string in LSB order.

  Returns:
    A valid Bluetooth device address.
  """
  if is_valid_address(lsb_address):
    return lsb_address
  if _RAW_ADDRESS_PATTERN.match(lsb_address):
    return ':'.join(
        reversed(
            [
                matched.group(0)
                for matched in _ONE_BYTE_PATTERN.finditer(lsb_address)
            ]
        )
    )
  raise ValueError(f'Cannot convert {lsb_address} to Bluetooth device address.')


def reverse_fp_model_id(fp_model_id: str) -> str:
  """Reverses the Fast Pair model ID and add colons."""
  if fp_model_id.startswith('0x'):
    fp_model_id = fp_model_id[2:]
  if _RAW_MODEL_ID_PATTERN.match(fp_model_id):
    return ':'.join(
        reversed(
            [
                matched.group(0)
                for matched in _ONE_BYTE_PATTERN.finditer(fp_model_id)
            ]
        )
    ).lower()
  raise ValueError(f'Invalid Fast Pair model ID {fp_model_id}.')


def decode_fp_private_key(private_key: str) -> str:
  """Decodes the Fast Pair private key to hex string."""
  try:
    decoded_private_key = base64.b64decode(private_key.encode('ascii'))
  except ValueError as e:
    raise ValueError(
        'Invalid Fast Pair private key: failed to base64-decode.'
    ) from e

  if len(decoded_private_key) != 32:
    raise ValueError(
        'Invalid Fast Pair private key: expected 32 decoded bytes, got'
        f' {len(decoded_private_key)}.'
    )

  return decoded_private_key.hex()


def redact_config(config: Any) -> Any:
  """Returns a copy of `config` with non-empty `password` fields redacted."""
  if isinstance(config, Mapping):
    redacted: dict[Any, Any] = {}
    for key, value in config.items():
      if key == 'password' and value not in ('', None):
        redacted[key] = _REDACTED_VALUE
      else:
        redacted[key] = redact_config(value)
    return redacted
  if isinstance(config, list):
    return [redact_config(item) for item in config]
  if isinstance(config, tuple):
    return tuple(redact_config(item) for item in config)
  if isinstance(config, str) and 'password' in config:
    try:
      parsed = json.loads(config)
    except json.JSONDecodeError:
      return config
    if isinstance(parsed, (Mapping, list)):
      return json.dumps(redact_config(parsed))
  return config


def redact_fp_private_key(hex_key: str | None) -> str:
  """Returns a head/tail fingerprint of a hex Fast Pair private key."""
  if hex_key is None:
    return 'None'
  if len(hex_key) <= 8:
    return _REDACTED_VALUE
  return f'{hex_key[:4]}...{hex_key[-4:]}'


def describe_fp_private_key_mismatch(
    expected_hex: str, actual_hex: str | None
) -> str:
  """Describes a Fast Pair private key mismatch without logging the full key."""
  summary = (
      f'expected {redact_fp_private_key(expected_hex)},'
      f' got {redact_fp_private_key(actual_hex)}'
  )
  if actual_hex is None:
    return summary
  if len(actual_hex) != len(expected_hex):
    return (
        f'{summary} (length mismatch: expected {len(expected_hex)} hex chars,'
        f' got {len(actual_hex)})'
    )

  total_bytes = len(expected_hex) // 2
  mismatches: list[tuple[int, str, str]] = []
  for byte_index in range(total_bytes):
    offset = byte_index * 2
    expected_byte = expected_hex[offset : offset + 2]
    actual_byte = actual_hex[offset : offset + 2]
    if expected_byte != actual_byte:
      mismatches.append((byte_index, expected_byte, actual_byte))

  if not mismatches:
    return summary
  if len(mismatches) <= _MAX_DETAILED_KEY_MISMATCH_BYTES:
    details = ', '.join(
        f'byte[{idx}]: expected {exp}, got {act}'
        for idx, exp, act in mismatches
    )
    return (
        f'{summary} ({len(mismatches)}/{total_bytes} bytes differ: {details})'
    )
  first_index = mismatches[0][0]
  return (
      f'{summary} ({len(mismatches)}/{total_bytes} bytes differ; first'
      f' mismatch at byte[{first_index}])'
  )
