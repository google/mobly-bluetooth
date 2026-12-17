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

"""POSIX host platform implementation for mobly_bluetooth."""

from __future__ import annotations

import pathlib

_DEVICE_DIRECTORY = '/dev/'


def is_serial_device_path(serial_port: str) -> bool:
  """Whether `serial_port` is a device path under `/dev/`.

  Serial ports on Linux and macOS are device nodes under `/dev/`, possibly
  reached through a udev symlink such as `/dev/serial/by-id/...`. Anything
  else is rejected, so that a mistyped port can never make the serial tools
  run on an ordinary file.

  Args:
    serial_port: The serial port name to check.

  Returns:
    True if the name is a printable path below `/dev/` that does not step out
    of it with a `..` component.
  """
  if not serial_port.startswith(_DEVICE_DIRECTORY):
    return False
  if not serial_port.isprintable():
    return False
  components = pathlib.PurePosixPath(serial_port).parts
  # `/`, `dev` and at least one component for the device itself.
  return len(components) > 2 and '..' not in components


_POSIX_FILENAME_CHAR_REPLACEMENTS = str.maketrans({
    '/': '_',
    '\x00': '0',
})


class PosixHostPlatform:
  """Host platform capabilities for Linux and other POSIX hosts."""

  def __init__(self, *, is_linux: bool = True) -> None:
    """Initializes the POSIX host platform.

    Args:
      is_linux: True on Linux hosts where local ALSA `arecord` and USB HID
        hard reset (`hidtool`) are supported; False on non-Linux POSIX hosts
        such as macOS.
    """
    self._is_linux = is_linux

  @property
  def default_enable_hard_reset(self) -> bool:
    """True on Linux hosts; False on non-Linux POSIX hosts."""
    return self._is_linux

  @property
  def supports_local_audio_recording(self) -> bool:
    """True on Linux hosts (ALSA `arecord`); False on non-Linux POSIX hosts."""
    return self._is_linux

  def sanitize_local_filename(self, filename: str) -> str:
    """Sanitizes POSIX-illegal characters while keeping colons intact."""
    sanitized = filename.translate(_POSIX_FILENAME_CHAR_REPLACEMENTS)
    if sanitized in ('', '.', '..'):
      return '_'
    return sanitized

  def is_valid_serial_port(self, serial_port: str) -> bool:
    """Whether `serial_port` is a valid POSIX serial device path."""
    return is_serial_device_path(serial_port)
