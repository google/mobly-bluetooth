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

"""Host-OS primitives and the single point of platform dispatch.

This module only answers questions about the operating system the Mobly host
runs on. It builds no controller or transport objects and depends on nothing
else in the package, so every other module can depend on it.
"""

from __future__ import annotations

import logging
import sys
import tempfile
import threading
from typing import Protocol, runtime_checkable

from mobly_bluetooth.lib import _host_platform_posix
from mobly_bluetooth.lib import _host_platform_windows

PosixHostPlatform = _host_platform_posix.PosixHostPlatform
WindowsHostPlatform = _host_platform_windows.WindowsHostPlatform

_DEFAULT_LOG_ROOT_PREFIX = 'mobly_bluetooth_logs_'


@runtime_checkable
class HostPlatform(Protocol):
  """Encapsulates host-OS differences for local controller operations."""

  @property
  def default_enable_hard_reset(self) -> bool:
    """Whether local BES devices default to attempting USB HID hard reset."""

  @property
  def supports_local_audio_recording(self) -> bool:
    """Whether local ALSA `arecord` audio recording is supported."""

  def sanitize_local_filename(self, filename: str) -> str:
    """Sanitizes a filename so it is valid on this host's filesystem."""

  def is_valid_serial_port(self, serial_port: str) -> bool:
    """Whether `serial_port` names a valid local serial port on this host."""


_host_platform_override: HostPlatform | None = None

_default_log_root_lock = threading.Lock()
_default_log_root: str | None = None


def _detect_host_platform() -> HostPlatform:
  """Selects the host platform implementation for the running interpreter OS."""
  if sys.platform == 'win32':
    return WindowsHostPlatform()
  return PosixHostPlatform(is_linux=sys.platform.startswith('linux'))


def get_host_platform() -> HostPlatform:
  """Returns the active `HostPlatform` (override if set, else auto-detected)."""
  if _host_platform_override is not None:
    return _host_platform_override
  return _detect_host_platform()


def set_host_platform(platform: HostPlatform | None) -> None:
  """Overrides the active `HostPlatform`.

  Args:
    platform: Platform to use, or None to restore OS auto-detection.
  """
  global _host_platform_override
  _host_platform_override = platform


def is_valid_posix_serial_port_name(serial_port: str) -> bool:
  """Whether `serial_port` names a POSIX serial device path under `/dev/`.

  Remote BES boards always attach to a Linux host over SSH, and local shell
  transports always target a POSIX host. This helper enforces the `/dev/`
  device-path contract regardless of the Mobly host's own OS.

  Args:
    serial_port: The serial port name to check.

  Returns:
    True if the name is a printable path below `/dev/` with no `..` traversal.
  """
  return _host_platform_posix.is_serial_device_path(serial_port)


def get_default_log_root() -> str:
  """Returns the directory controllers log to outside of a Mobly test run.

  Mobly sets `logging.log_path` during a test run. A controller created without
  one still needs somewhere to write its logs, and a fixed name under the
  shared temporary directory could be created ahead of time by another user of
  the host. This directory is created on first use, with a random name and
  access for the current user only, and is then shared by every controller in
  the process.

  It is left in place when the process exits: those logs are all there is to
  debug a run that had no Mobly log directory.
  """
  global _default_log_root
  with _default_log_root_lock:
    if _default_log_root is None:
      _default_log_root = tempfile.mkdtemp(prefix=_DEFAULT_LOG_ROOT_PREFIX)
      logging.info(
          'No Mobly log directory is set; writing controller logs to %s',
          _default_log_root,
      )
    return _default_log_root
