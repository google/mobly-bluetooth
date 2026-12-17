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

"""Serial transports that carry the log stream and commands of a BES board.

A transport owns the two things a BES board needs from its serial port: a
reader that streams everything the board prints into a log file, and a way to
write a command line to the board. `BesSerialTransport` is the contract;
there is one implementation per way of reaching the port:

*   `RemoteSshSerialTransport`: the board is plugged into a remote Linux host
    and driven with shell tools over SSH.
*   `LocalShellSerialTransport`: the board is plugged into this POSIX host and
    driven with the same shell tools locally.
"""

from __future__ import annotations

from collections.abc import Callable
import dataclasses
import logging
import pathlib
import re
import shlex
import subprocess
from typing import Any, Protocol, runtime_checkable

from mobly import utils as mobly_utils
from mobly_bluetooth.lib import host_platform
from mobly_bluetooth.lib import ssh as ssh_lib

# `printf` format that writes its argument followed by the `\r\n` that ends a
# command line on the BES UART.
_PRINTF_COMMAND_FORMAT = '%s\\r\\n'


class Error(Exception):
  """A BES serial transport operation failed."""


class CommandError(Error):
  """A command could not be written to the BES serial port."""


@dataclasses.dataclass(frozen=True, repr=False)
class SerialCommand:
  """A command line for the BES UART, with a rendering that is safe to log.

  Some commands carry a secret, such as the Fast Pair private key. Those are
  built with `redacted` set, and everything that shows a command to a human
  (logs, error messages, `str()`, `repr()`) uses that text. Only the code
  that writes to the serial port reads `payload`.

  Attributes:
    payload: The exact text to write to the UART, without the line terminator.
    redacted: The text to show instead of `payload`. None if `payload` holds
      no secret and can be shown as is.
  """

  payload: str
  redacted: str | None = None

  def __str__(self) -> str:
    return self.payload if self.redacted is None else self.redacted

  def __repr__(self) -> str:
    return f'SerialCommand({str(self)!r})'


@runtime_checkable
class BesSerialTransport(Protocol):
  """Streams the serial log of a BES board and writes commands to it.

  Every implementation keeps to the same lifecycle:

  *   `is_alive` is False until `start()` returns, and False again once
      `stop()` or `detach()` returns.
  *   A `start()` that raises leaves nothing behind: no reader, no open
      handle, and `is_alive` is False.
  *   `start()` on a started transport stops the previous stream first.
  *   `stop()` can be called any number of times, started or not.
  *   `detach()` never sends anything to a remote host.
  """

  @property
  def is_alive(self) -> bool:
    """True while this transport holds a started serial log stream."""

  def start(self, log_path: pathlib.Path) -> None:
    """Configures the serial port and starts streaming its output.

    Args:
      log_path: The file on this host the serial output is written to.

    Raises:
      Error: If the serial port cannot be opened.
    """

  def send_command(self, command: SerialCommand) -> None:
    """Writes a command line to the BES UART.

    Connection-layer errors from the underlying transport (such as
    `ssh.SSH_ERRORS`, including `ssh.ExecuteCommandError`) are raised
    unchanged. Transports that surface local write failures directly raise
    `CommandError`.

    Args:
      command: The command to write.

    Raises:
      CommandError: If a transport reports a failed write directly.
      Error: If the transport has no serial port to write to.
    """

  def stop(self) -> None:
    """Stops the serial log stream and releases what the transport holds.

    `is_alive` is False afterwards, including when stopping raises.
    """

  def detach(self) -> None:
    """Lets go of the stream without sending anything to a remote host."""


# The shell commands below are built from argument lists, so that every
# argument is quoted in one place instead of at each call site.


def _validate_posix_serial_port(serial_port: str) -> None:
  """Ensures `serial_port` is a POSIX device path under `/dev/`."""
  if not host_platform.is_valid_posix_serial_port_name(serial_port):
    raise ValueError(
        'Invalid POSIX serial port, expected a device path under /dev/:'
        f' {serial_port!r}'
    )


def _grant_port_access_command(serial_port: str) -> str:
  return shlex.join(['sudo', 'chmod', 'a+rw', serial_port])


def _configure_port_command(serial_port: str, baud_rate: int) -> str:
  return shlex.join(
      ['stty', '-echo', '-F', serial_port, 'speed', str(baud_rate), 'raw']
  )


def _read_port_command(serial_port: str) -> str:
  return shlex.join(['cat', serial_port])


def _write_port_command(text: str, serial_port: str) -> str:
  write = shlex.join(['printf', _PRINTF_COMMAND_FORMAT, text])
  return f'{write} > {shlex.quote(serial_port)}'


def _claim_port_command(username: str, serial_port: str) -> str:
  # Matches the command line of the reader started by `_read_port_command()`.
  # Anchored so that it matches the reader itself and not the shell this
  # command runs in.
  pattern = f'^cat {re.escape(serial_port)}$'
  claim = shlex.join(['pkill', '-u', username, '-f', pattern])
  return f'{claim} || true'


class RemoteSshSerialTransport:
  """BES serial transport over an SSH connection to a remote Linux host."""

  def __init__(
      self,
      *,
      get_ssh: Callable[[], ssh_lib.SSHProxy],
      is_session_connected: Callable[[], bool],
      serial_port: str,
      baud_rate: int,
      username: str,
      remote_command_timeout_seconds: float,
      log: logging.Logger | logging.LoggerAdapter[Any],
  ) -> None:
    """Initializes the instance.

    Args:
      get_ssh: Callable returning the current `SSHProxy`. Called on every use
        and never cached: the session is replaced when it reconnects.
      is_session_connected: Callable returning whether the SSH session is
        connected, without opening one.
      serial_port: The serial port path on the remote host, for example
        `/dev/ttyUSB0`.
      baud_rate: The baud rate in bits per second.
      username: The remote user, whose stale serial readers are claimed.
      remote_command_timeout_seconds: Timeout of the housekeeping command run
        before the reader is started.
      log: Logger used for diagnostic messages.

    Raises:
      ValueError: If `serial_port` is not a POSIX device path under `/dev/`.
    """
    _validate_posix_serial_port(serial_port)
    self._get_ssh = get_ssh
    self._is_session_connected = is_session_connected
    self._serial_port = serial_port
    self._baud_rate = baud_rate
    self._username = username
    self._remote_command_timeout_seconds = remote_command_timeout_seconds
    self._log = log
    self._process: ssh_lib.RemotePopen | None = None

  @property
  def is_alive(self) -> bool:
    """True while the handle of the remote serial reader is held."""
    return self._process is not None

  def _claim_serial_port(self, ssh: ssh_lib.SSHProxy) -> None:
    """Makes sure no earlier reader of ours still holds the serial port.

    Two readers on one serial port corrupt each other's stream, and a reader
    can outlive the session that started it: when the network blackholes, this
    side gives up the session and reconnects while the remote sshd, unaware,
    keeps the old reader alive until its own TCP times out. Rather than
    tracking that reader's PID across sessions and reboots, whoever is about
    to open the port kills whatever reader of ours is on it. Idempotent, and
    a no-op in the common case where nothing is there.

    Args:
      ssh: The session to run the command on.
    """
    ssh.execute_command(
        _claim_port_command(self._username, self._serial_port),
        timeout=self._remote_command_timeout_seconds,
    )

  def start(self, log_path: pathlib.Path) -> None:
    """Configures the remote TTY, claims the port and starts the reader."""
    self.stop()
    ssh = self._get_ssh()
    ssh.execute_command(
        _configure_port_command(self._serial_port, self._baud_rate)
    )
    self._claim_serial_port(ssh)
    self._process = ssh.start_remote_process(
        _read_port_command(self._serial_port),
        get_pty=True,
        output_file_path=str(log_path),
    )

  def send_command(self, command: SerialCommand) -> None:
    """Writes a command to the remote serial port over SSH.

    Propagates `ssh_lib.SSH_ERRORS` (including `ssh_lib.ExecuteCommandError`)
    unchanged, preserving prior `BesDevice` behavior.

    Args:
      command: The command to write.
    """
    write_command = _write_port_command(command.payload, self._serial_port)
    ssh = self._get_ssh()
    if command.redacted is None:
      ssh.execute_command(write_command)
      return
    ssh.execute_command(
        write_command,
        display_command=_write_port_command(
            command.redacted, self._serial_port
        ),
    )

  def stop(self) -> None:
    """Kills the remote reader if the SSH session is live, then drops it."""
    try:
      if self._process is not None:
        if self._is_session_connected():
          self._process.kill()
        else:
          self._log.debug(
              'Skipping the remote log process kill; the SSH session is gone.'
          )
    finally:
      self._process = None

  def detach(self) -> None:
    """Drops the remote reader handle without sending anything over SSH."""
    self._process = None


class LocalShellSerialTransport:
  """BES serial transport for a board plugged into this POSIX host.

  Drives the port with the same `stty`, `cat` and `printf` tools as
  `RemoteSshSerialTransport`, run on this host.
  """

  def __init__(
      self,
      *,
      serial_port: str,
      baud_rate: int,
      log: logging.Logger | logging.LoggerAdapter[Any],
  ) -> None:
    """Initializes the instance.

    Args:
      serial_port: The serial port path on this host, for example
        `/dev/ttyUSB0`.
      baud_rate: The baud rate in bits per second.
      log: Logger used for diagnostic messages.

    Raises:
      ValueError: If `serial_port` is not a POSIX device path under `/dev/`.
    """
    _validate_posix_serial_port(serial_port)
    self._serial_port = serial_port
    self._baud_rate = baud_rate
    self._log = log
    self._process: subprocess.Popen[Any] | None = None

  @property
  def is_alive(self) -> bool:
    """True while the handle of the local serial reader is held."""
    return self._process is not None

  def start(self, log_path: pathlib.Path) -> None:
    """Grants access to the TTY, configures it and starts the reader."""
    self.stop()
    # Set the TTY permissions to avoid a permission denied error.
    mobly_utils.run_command(
        _grant_port_access_command(self._serial_port), shell=True
    )
    mobly_utils.run_command(
        _configure_port_command(self._serial_port, self._baud_rate),
        shell=True,
    )
    read_command = _read_port_command(self._serial_port)
    self._process = mobly_utils.start_standing_subprocess(
        f'{read_command} > {shlex.quote(str(log_path))}', shell=True
    )

  def send_command(self, command: SerialCommand) -> None:
    """Writes a command to the local serial port.

    Plain commands delegate to `mobly_utils.run_command` without raising on
    non-zero exit, preserving prior `BesDevice` behavior. Redacted commands run
    via `subprocess.run` and raise `CommandError` on non-zero exit.

    Args:
      command: The command to write.

    Raises:
      CommandError: If a redacted command exits with a non-zero status.
    """
    write_command = _write_port_command(command.payload, self._serial_port)
    if command.redacted is None:
      mobly_utils.run_command(write_command, shell=True)
      return

    # `mobly_utils.run_command` logs the command line it runs, so a command
    # that carries a secret is run directly and only its redacted form logged.
    display_command = _write_port_command(command.redacted, self._serial_port)
    self._log.debug('Running local command: %s', display_command)
    result = subprocess.run(
        write_command, shell=True, check=False, capture_output=True
    )
    if result.returncode != 0:
      stderr_text = result.stderr.decode('utf-8', errors='replace').strip()
      raise CommandError(
          f'Local command failed (exit code {result.returncode}):'
          f' {display_command} ({stderr_text})'
      )

  def stop(self) -> None:
    """Stops the local reader."""
    try:
      if self._process is not None:
        mobly_utils.stop_standing_subprocess(self._process)
    finally:
      self._process = None

  def detach(self) -> None:
    """Stops the local reader; nothing here lives on a remote host."""
    self.stop()
