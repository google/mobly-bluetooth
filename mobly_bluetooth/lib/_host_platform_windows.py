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

"""Windows host platform implementation for mobly_bluetooth."""

from __future__ import annotations

import re

# `COM3`, or the `\\.\COM10` device form Windows needs above `COM9`.
_COM_PORT_PATTERN = re.compile(r'(?:\\\\\.\\)?COM[1-9][0-9]*', re.IGNORECASE)


def is_com_port_name(serial_port: str) -> bool:
  """Whether `serial_port` is a Windows COM port name such as `COM3`."""
  return _COM_PORT_PATTERN.fullmatch(serial_port) is not None

_WINDOWS_MAX_FILENAME_LENGTH = 237
_WINDOWS_RESERVED_FILENAME_PREFIX = 'mobly_'
_WINDOWS_RESERVED_NAME_PATTERN = re.compile(
    r'^(CON|PRN|AUX|NUL|(COM|LPT)[0-9\u00b9\u00b2\u00b3]) *(\.|$)',
    re.IGNORECASE,
)
# Matches `mobly.logger.WINDOWS_RESERVED_CHARACTERS_REPLACEMENTS` plus ASCII
# control characters `\x01`-`\x1f`.
_WINDOWS_FILENAME_CHAR_REPLACEMENTS = str.maketrans({
    '<': '-',
    '>': '-',
    ':': '-',
    '"': '_',
    '/': '_',
    '\\': '_',
    '|': ',',
    '?': ',',
    '*': ',',
    '\x00': '0',
    **{chr(code): '_' for code in range(1, 32)},
})


def _truncate_filename(filename: str, max_length: int) -> str:
  """Truncates `filename` to `max_length`, preserving a trailing extension."""
  if len(filename) <= max_length:
    return filename
  parts = filename.rsplit('.', 1)
  if len(parts) == 2 and len(parts[1]) < max_length - 1:
    stem, ext = parts
    return f'{stem[: max_length - len(ext) - 1]}.{ext}'
  return filename[:max_length]


class WindowsHostPlatform:
  """Host platform capabilities for Windows hosts."""

  @property
  def default_enable_hard_reset(self) -> bool:
    """False on Windows because local Linux `hidtool` is unavailable."""
    return False

  @property
  def supports_local_audio_recording(self) -> bool:
    """False on Windows because local ALSA `arecord` is unavailable."""
    return False

  def sanitize_local_filename(self, filename: str) -> str:
    """Sanitizes Windows-illegal characters, reserved names, and length."""
    sanitized = filename.translate(_WINDOWS_FILENAME_CHAR_REPLACEMENTS)
    sanitized = _truncate_filename(sanitized, _WINDOWS_MAX_FILENAME_LENGTH)
    if not sanitized.strip('. '):
      return '_'
    if sanitized.endswith(('.', ' ')):
      sanitized = sanitized.rstrip('. ') + '_'
    if _WINDOWS_RESERVED_NAME_PATTERN.match(sanitized):
      sanitized = _truncate_filename(
          _WINDOWS_RESERVED_FILENAME_PREFIX + sanitized,
          _WINDOWS_MAX_FILENAME_LENGTH,
      )
      if sanitized.endswith(('.', ' ')):
        sanitized = sanitized.rstrip('. ') + '_'
    return sanitized

  def is_valid_serial_port(self, serial_port: str) -> bool:
    """Whether `serial_port` is a valid Windows COM port name."""
    return is_com_port_name(serial_port)
