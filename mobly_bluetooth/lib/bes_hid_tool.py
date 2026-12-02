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

"""HID tool for BES boards."""

from collections.abc import Sequence
import contextlib
import datetime
from importlib import resources
import logging
import pathlib
import re
import shlex
import tempfile
import time

from mobly import utils as mobly_utils
from mobly_bluetooth.lib import ssh as ssh_lib

# Package check and installation constants for the hidapi library.
_HIDAPI_PKG_NAME = 'libhidapi-dev'
_DPKG_STATUS_FORMAT = '-f=${Status}'
_HIDLIB_INSTALLED_STATUS = 'install ok installed'
_UNUSED_APT_CONFIG_FILE = '/etc/apt/apt.conf.d/99defaultrelease'

# The directory path pattern to save cache files on Raspberry Pi.
_REMOTE_CACHE_DIR_PATH = '/home/{username}/.cache'

_DEFAULT_HIDTOOL_SOURCE_NAME = 'hidtool.c'
_DEFAULT_HIDTOOL_NAME = 'hidtool.o'

_MCU_VERSION_PATTERN = re.compile(r'V\d\.\d\.\d')
_STABLE_MCU_VERSION = 'V1.0.3'

# Timeouts for waiting for the BES boards to be ready.
_SHORT_TIMEOUT = datetime.timedelta(seconds=10)
_LONG_TIMEOUT = datetime.timedelta(seconds=30)


def _hid_tool_code_path() -> contextlib.AbstractContextManager[pathlib.Path]:
  """Returns a context manager yielding a local filesystem path to hidtool.c."""
  parent_package = (__package__ or '').rpartition('.')[0]
  if parent_package:
    return resources.as_file(
        resources.files(parent_package).joinpath(
            'tools', _DEFAULT_HIDTOOL_SOURCE_NAME
        )
    )
  return contextlib.nullcontext(
      pathlib.Path(__file__).resolve().parent.parent
      / 'tools'
      / _DEFAULT_HIDTOOL_SOURCE_NAME
  )


def _run_remote_sudo(
    ssh: ssh_lib.SSHProxy,
    command_args: Sequence[str],
    password: str,
) -> str:
  """Runs a privileged command on Raspberry Pi without exposing the password."""
  quoted_command = shlex.join(command_args)
  if password:
    return ssh.execute_command(
        f"sudo -S -p '' -- {quoted_command}",
        stdin_input=f'{password}\n',
    )
  return ssh.execute_command(f'sudo -n -- {quoted_command}')


def _is_hidapi_installed_local() -> bool:
  """Returns True if libhidapi-dev is installed on the Mobly host."""
  ret, stdout, _ = mobly_utils.run_command(
      ['dpkg-query', '-W', _DPKG_STATUS_FORMAT, _HIDAPI_PKG_NAME]
  )
  return ret == 0 and _HIDLIB_INSTALLED_STATUS.encode('utf-8') in stdout


def _install_hidapi_lib_local() -> None:
  """Installs hidapi library on Mobly host."""
  if _is_hidapi_installed_local():
    logging.info('HID library is already installed.')
    return

  mobly_utils.run_command(['sudo', 'apt-get', 'update'])
  mobly_utils.run_command(
      ['sudo', 'apt-get', '-y', 'install', _HIDAPI_PKG_NAME]
  )

  if not _is_hidapi_installed_local():
    raise RuntimeError('Failed to install HID library on host.')


def _install_hidapi_lib_remote(
    ssh: ssh_lib.SSHProxy,
    password: str,
) -> None:
  """Installs the hidapi library on Raspberry Pi."""
  try:
    status_output = ssh.execute_command(
        shlex.join(['dpkg-query', '-W', _DPKG_STATUS_FORMAT, _HIDAPI_PKG_NAME])
    )
    if _HIDLIB_INSTALLED_STATUS in status_output:
      logging.info('HID library is already installed.')
      return
  except ssh_lib.SSH_ERRORS:
    pass

  if ssh.is_file(_UNUSED_APT_CONFIG_FILE):
    _run_remote_sudo(ssh, ['rm', '-f', _UNUSED_APT_CONFIG_FILE], password)
  _run_remote_sudo(
      ssh, ['apt-get', '--allow-releaseinfo-change', 'update'], password
  )
  _run_remote_sudo(
      ssh, ['apt-get', '-y', 'install', _HIDAPI_PKG_NAME], password
  )


def _push_code_file_to_remote(ssh: ssh_lib.SSHProxy, username: str) -> None:
  """Pushes the HID tool source code to Raspberry Pi."""
  remote_hid_code_path = str(
      pathlib.PurePosixPath(
          _REMOTE_CACHE_DIR_PATH.format(username=username),
          _DEFAULT_HIDTOOL_SOURCE_NAME,
      )
  )
  if ssh.is_file(remote_hid_code_path):
    try:
      ssh.rm_file(remote_hid_code_path)
    except IOError:
      return

  with _hid_tool_code_path() as local_hid_code_path:
    ssh.push(
        local_src_filename=str(local_hid_code_path),
        remote_dest_filename=remote_hid_code_path,
        change_permission=True,
    )


def _compile_hidtool_local(output_file_path: pathlib.Path) -> None:
  """Compiles HID tool source code to `output_file_path` on Mobly host."""
  with _hid_tool_code_path() as local_hid_code_path:
    ret, _, stderr = mobly_utils.run_command([
        'gcc',
        '-o',
        str(output_file_path),
        str(local_hid_code_path),
        '-lhidapi-hidraw',
    ])
  if ret != 0 or not output_file_path.is_file():
    error_detail = stderr.decode('utf-8', errors='replace').strip()
    raise FileNotFoundError(
        f'Failed to compile HID tool (exit code {ret}): {error_detail}'
    )
  logging.info('HID tool compiled as %s', output_file_path)


def _compile_hidtool_remote(ssh: ssh_lib.SSHProxy, username: str) -> None:
  """Compiles the HID tool source code to a binary on Raspberry Pi."""
  remote_cache_dir_path = _REMOTE_CACHE_DIR_PATH.format(username=username)
  remote_hid_code_path = str(
      pathlib.PurePosixPath(remote_cache_dir_path, _DEFAULT_HIDTOOL_SOURCE_NAME)
  )
  output_file_path = str(
      pathlib.PurePosixPath(remote_cache_dir_path, _DEFAULT_HIDTOOL_NAME)
  )
  if not ssh.is_file(remote_hid_code_path):
    raise RuntimeError('HID tool source file not found.')

  ssh.execute_command(
      shlex.join([
          'gcc',
          '-o',
          output_file_path,
          remote_hid_code_path,
          '-lhidapi-hidraw',
      ])
  )
  logging.info('HID tool compiled as %s', output_file_path)


def _run_hidtool_local(action_command: str, tool_path: pathlib.Path) -> str:
  """Runs HID tool on Mobly host."""
  logging.info('HID run command: %s', action_command)
  ret, stdout, stderr = mobly_utils.run_command(
      ['sudo', str(tool_path), action_command],
      universal_newlines=True,
  )
  if ret != 0:
    raise RuntimeError(
        f'HID command {action_command!r} failed (exit code {ret}): {stderr}'
    )
  return stdout


def _run_hidtool_remote(
    action_command: str,
    ssh: ssh_lib.SSHProxy,
    username: str,
    password: str,
) -> str:
  """Runs the HID tool on Raspberry Pi and sends a command to BES boards."""
  tool_path = pathlib.PurePosixPath(
      _REMOTE_CACHE_DIR_PATH.format(username=username),
      _DEFAULT_HIDTOOL_NAME,
  )
  logging.info('HID run command: %s', action_command)
  return _run_remote_sudo(ssh, [str(tool_path), action_command], password)


def _check_mcu_version_local(tool_path: pathlib.Path) -> None:
  """Checks if the MCU version is a stable version on Mobly host.

  BES v2 board has 2 USB ports, 1 for remote control and 1 for data streaming.
  Each port requires a different firmware. The MCU firmware controls button
  press and the BT firmware controls data streaming and other BT features.

  The MCU firmware can only be flashed manually. So we need to check if
  the current MCU version is a stable version. If not, please file a ticket to
  the lab team to flash the MCU firmware.

  Args:
    tool_path: Path to the compiled local `hidtool` binary.

  Raises:
    RuntimeError: If the MCU version is not a stable version.
  """
  version_result = _run_hidtool_local('WLTVER?', tool_path)
  for matched in _MCU_VERSION_PATTERN.findall(version_result):
    if matched != _STABLE_MCU_VERSION:
      raise RuntimeError(
          f'Current MCU version {matched} is not a stable version.'
          ' Please flash the MCU firmware to the stable version'
          f' {_STABLE_MCU_VERSION}.'
      )


def _check_mcu_version_remote(
    ssh: ssh_lib.SSHProxy, username: str, password: str
) -> None:
  """Checks if the MCU version is a stable version.

  BES v2 board has 2 USB ports, 1 for remote control and 1 for data streaming.
  Each port requires a different firmware. The MCU firmware controls button
  press and the BT firmware controls data streaming and other BT features.

  The MCU firmware can only be flashed manually. So we need to check if
  the current MCU version is a stable version. If not, please file a ticket to
  the lab team to flash the MCU firmware.

  Args:
    ssh: The SSH proxy to the Raspberry Pi.
    username: The username of the Raspberry Pi.
    password: The password of the Raspberry Pi.

  Raises:
    RuntimeError: If the MCU version is not a stable version.
  """
  version_result = _run_hidtool_remote('WLTVER?', ssh, username, password)
  for matched in _MCU_VERSION_PATTERN.findall(version_result):
    if matched != _STABLE_MCU_VERSION:
      raise RuntimeError(
          f'Current MCU version {matched} is not a stable version.'
          ' Please flash the MCU firmware to the stable version'
          f' {_STABLE_MCU_VERSION}.'
      )


def power_on_remote(
    ssh: ssh_lib.SSHProxy,
    username: str,
    password: str,
) -> None:
  """Powers on the BES boards connected to Raspberry Pi."""
  # 1. Install required libraries on Raspberry Pi.
  _install_hidapi_lib_remote(ssh, password)

  # 2. Push and compile the HID tool on Raspberry Pi.
  _push_code_file_to_remote(ssh, username)
  _compile_hidtool_remote(ssh, username)

  # 3. Check the MCU version.
  _check_mcu_version_remote(ssh, username, password)
  time.sleep(_SHORT_TIMEOUT.total_seconds())

  # 4. Run power on and reboot commands one by one to recover the BES boards.
  _run_hidtool_remote('mobly_test:power_on', ssh, username, password)
  time.sleep(_LONG_TIMEOUT.total_seconds())
  _run_hidtool_remote('mobly_test:reboot', ssh, username, password)
  time.sleep(_LONG_TIMEOUT.total_seconds())


def power_on_local() -> None:
  """Powers on the BES boards connected to Mobly host."""
  # 1. Install required libraries on host.
  _install_hidapi_lib_local()

  # 2. Compile and run the HID tool inside a private temporary directory.
  with tempfile.TemporaryDirectory() as temp_dir:
    tool_path = pathlib.Path(temp_dir, _DEFAULT_HIDTOOL_NAME)
    _compile_hidtool_local(tool_path)

    # 3. Check the MCU version.
    _check_mcu_version_local(tool_path)
    time.sleep(_SHORT_TIMEOUT.total_seconds())

    # 4. Run power on and reboot commands one by one to recover the BES boards.
    _run_hidtool_local('mobly_test:power_on', tool_path)
    time.sleep(_LONG_TIMEOUT.total_seconds())
    _run_hidtool_local('mobly_test:reboot', tool_path)
    time.sleep(_LONG_TIMEOUT.total_seconds())
