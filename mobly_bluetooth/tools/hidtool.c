/*
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include <hidapi/hidapi.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#define SEND_SIZE 65
#define RECV_SIZE 129

#define VID 0x0416
#define PID 0xc145

#define TIMEOUT 10000

int main(int argc, char *argv[]) {
  if (argc <= 1) {
    printf("Requires argument `command`.");
    return 1;
  }

  size_t cmd_len = strlen(argv[1]);
  if (cmd_len >= SEND_SIZE - 1) {
    fprintf(stderr, "Command too long (max %d bytes).\n", SEND_SIZE - 2);
    return 1;
  }

  unsigned char send_buf[SEND_SIZE];
  memset(send_buf, 0, sizeof(send_buf));
  memcpy(send_buf + 1, argv[1], cmd_len);

  printf("++hidapi test %s\n\r", __DATE__);
  int res = hid_init();
  printf("hid_init result = %d\n\r", res);

  struct hid_device_info *devs = hid_enumerate(VID, PID);
  struct hid_device_info *temp = devs;
  int failed_count = 0;
  while (temp) {
    printf("===================================\n\r");
    printf("Open HID device:\n\r");
    printf("  Path = %s\n\r", temp->path);
    printf("  Manufacturer String: %ls\n\r", temp->manufacturer_string);
    printf("  Product String: %ls\n\r", temp->product_string);
    printf("  Serial Number: %ls\n\r", temp->serial_number);

    hid_device *handle = hid_open_path(temp->path);
    if (!handle) {
      printf("Unable to open device (%s %s)\n\r", __TIME__, __DATE__);
      failed_count++;
      temp = temp->next;
      continue;
    }

    printf("start writing and reading\n\r");
    printf("Write cmd = %s\n", &send_buf[1]);
    int res = hid_write(handle, send_buf, SEND_SIZE);
    if (res == -1) {
      printf("HID write failed. Error: %ls\r\n", hid_error(handle));
      failed_count++;
      temp = temp->next;
      continue;
    }
    printf("HID write length = %d\n\r", res);

    unsigned char recv_buf[RECV_SIZE + 1];
    memset(recv_buf, 0, sizeof(recv_buf));
    res = hid_read_timeout(handle, recv_buf, RECV_SIZE, TIMEOUT);
    if (res < 0) {
      printf("HID read failed. Error: %ls\r\n", hid_error(handle));
      hid_close(handle);
      failed_count++;
      temp = temp->next;
      continue;
    }
    recv_buf[res] = '\0';
    printf("HID read length: %d, data: %s\n\r", res, recv_buf + 1);

    hid_close(handle);
    temp = temp->next;
  }

  hid_free_enumeration(devs);
  hid_exit();

  if (failed_count > 0) return 1;
  return 0;
}
