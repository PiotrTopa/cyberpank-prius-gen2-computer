# Bench regression test

Run after the car computer has been moved, re-cabled or reassembled. It proves
the wiring, in dependency order: every step needs the one before it.

Status of this document: every step has been run on the bench (2026-12-18 and
2026-12-19, see "Run log"). Open points are listed at the end.

All commands go to the backend on the phone. Shorthand used below, on the phone:

```sh
c()  { curl -s -m 5 -X POST -H 'Content-Type: application/json' -d "$2" \
       http://127.0.0.1:8080/api/v1/commands/$1; echo; }
st() { curl -s -m 5 http://127.0.0.1:8080/api/v1/state; }
log(){ journalctl -u prius-backend -b --no-pager; }
```

## 0. Reach the phone

1. External USB Wi-Fi card in the P52 (`lsusb` shows `0e8d:7612`). The profile
   `prius-ap-usb` connects by itself; the P52 gets `10.42.0.50`. Never move the
   internal Wi-Fi.
   - Nothing in `lsusb` and nothing in `dmesg`: the card has no contact. Reseat
     it; a controller rebind does not help.
2. `ssh user@10.42.0.1` and `systemctl is-active prius-backend` → `active`.
3. Without LTE the phone clock is wrong (no RTC) and `prius-netwatch` reboots
   the phone about 20 to 28 min after boot. Check `mmcli -m 0`; if the modem is
   not registered, switch the watchdog off until the next boot:

   ```sh
   sudo sh -c 'mkdir -p /run/systemd/system/prius-netwatch.service.d &&
     printf "[Unit]\nConditionPathExists=/nonexistent/bench-session\n" \
       > /run/systemd/system/prius-netwatch.service.d/99-lane-off.conf &&
     systemctl daemon-reload &&
     systemctl stop prius-netwatch.timer prius-netwatch-arm.timer'
   ```

## 1. Powerbox

Read `st` → `state.powerbox` and the boot lines in `log | grep -i powerbox`.

| Check | Pass |
|---|---|
| Link | `connected: true`, `powerbox_hb` counting, `log` shows `Powerbox BOOTED: role=powerbox v<fw>` |
| I2C bus | `c powerbox_i2c_scan '{}'`, then `log \| grep I2C_SCAN`: exactly `0x20` (PCF8574 relays), `0x40` (INA219), `0x76` (BMP280 outside). `0x77` and `0x38` are not fitted |
| INA219 | `system_voltage` about 12 to 14 V, `current_draw_a` not null |
| BMP280 | `bmp2_t` a room temperature, `bmp2_p` about 1000 hPa |
| Relay expander | `relays` is a list (not null), `relay_err_count` 0, no `ERROR RELAY` in the log |
| Phone temperatures | `poco_core_temp`, `hosts.poco.zones` plausible |
| Fan | `c set_fan '{"pct":100}'`, after ~8 s `fan_duty_pct` 100 and `fan_rpm` about 4200 to 4500; then `c fan_auto '{}'` and `fan_rpm` back to 0 at idle |
| ACC input | `acc_on` follows the bench ACC switch |

Reading the I2C scan:

- Every address from `0x8` to `0x77` answers: the bus is stuck (SDA held low).
  Usual causes: the sensors/relay board have no VCC (unpowered chips pull the
  lines down), the harness is shifted by one pin, or SDA is shorted to GND.
- Nothing answers / `no bus`: SDA and SCL not connected.
- The sensors are detected only when the firmware boots. After fixing the
  wiring, warm-reboot the firmware; the relay latch survives, so the MFD Pi
  and the hubs stay up (run 2026-12-18):

  ```sh
  sudo sh -c 'printf "{\"id\":0,\"d\":{\"a\":\"reboot\"}}\n" \
    > /dev/serial/by-id/usb-MicroPython_Board_in_FS_mode_503359277a7c699f-if00'
  ```

  The backend then logs `BOOTED ... reset_cause=3`.
- INA219 sign: `current_draw_a` must be positive (about 0.1 to 0.5 A on the
  bench). Negative current with a correct voltage means VIN+ and VIN- are
  swapped on the shunt.

Stop here if the I2C bus is not clean: the relays cannot be driven without it.

## 2. Relay box

Channels: 1 = powerbox restart (never switch directly), 2 = MFD Pi, 3 = CAN hub
(gateway + panda), 4 = camera hub, 5 = RS485 rail, 6 to 8 spare.

1. Spare channels click and read back:
   `c set_relay '{"channel":6,"on":true}'`, `relays` shows it, then off. Same
   for 7 and 8.
2. `relay_fix_count` and `relay_err_count` stay at 0 through the whole test.

## 3. MFD Pi

1. `c mfd_hold '{"on":true}'` (the MFD manager owns ch2; a direct `set_relay`
   is refused).
2. `state.connection`: `mfd_usb_power: true`, then `mfd_reachable: true` and
   `mfd_state` running, about 50 to 60 s after power.
3. From the phone: `ping 192.168.100.2`, `ssh piotr@192.168.100.2 uptime`.
4. `c mfd_hold '{"on":false}'` at the end of the session (step 4 uses it first).

## 4. Power-cycle every relay-attached device

For each device: off, confirm it is gone, on, confirm it is back.

| Device | Switch | Gone / back |
|---|---|---|
| MFD Pi (ch2) | `mfd_hold` off → wait for `mfd_state` off → on | ping `192.168.100.2`, link about 50 s after on |
| CAN hub (ch3) | `c set_relay '{"channel":3,"on":false}'` / `true` | `lsusb` on the phone: gateway and panda (`bbaa:ddcc`) leave and return within ~9 s; `connection.connected`, `gateway_version`, `panda_connected` |
| Camera hub (ch4) | `c roadsense_mode '{"mode":"off"}'` first, then `set_relay` 4 | `lsusb`: hub `2109:2817` on port 1-1.4 within ~1 s, plus the cameras behind it |
| RS485 rail (ch5) | `c satellite_power_hold '{"name":"bench","on":true}'` / `false` | `c satellite_discover '{}'`, satellites online in `state.satellites.nodes` |
| Powerbox itself (ch1) | `c powerbox_hard_restart '{}'` | link drops ~2 s, `BOOTED ... reset_cause=1` after ~7 s, every relay comes back off and the backend re-asserts them after 6 s |

Do the powerbox restart last: it drops everything else.

## 5. poco2 and its USB hub

poco2 (second phone, `10.42.0.94` on the `prius` AP) is started by the powerbox
through its power button (GP26); it is not on a relay.

1. `c poco2_mode '{"mode":"on"}'`. In `auto` with the key off the backend shuts
   poco2 down after a 20 min grace; `on` holds until the backend restarts.
2. Power on: `state.poco2.state` goes `booting` -> `on` with **one** press
   (`presses` counts them), `ssh_ok` true, 35 to 45 s after the 6 s press.
3. Button line (fw >= 2.4.4): `log | grep -E "btnv|btn_rel|'btn'"`. Pass: `b2`
   steady at about 1.8 V like `b1`, `bv` about 1.8 V before the press and `rec`
   about 1.8 V after it. A sawtooth between 2 and 3.3 V on `b2` means the
   phone's power chip is not idling properly (2026-12-18: contact fault on the
   phone board, cured by pressure on the back cover).
4. Restart: `c poco2_restart '{"force":false}'`: down after about 15 s, back
   by itself about 100 s after the request, `presses` unchanged.
5. USB hub: `ssh user@10.42.0.94 lsusb` shows the hub (Terminus `1a40:0101`)
   and the devices behind it, after the power-on and after the restart;
   `sudo dmesg | grep 'usb 1-1'` shows one enumeration, no disconnects.
6. Supply: `/var/log/poco2-diag.log` on poco2 (`poco2-diag.service`, 4 lines a
   second: boot id, uptime, battery-pad voltage and current): about 4.06 V.

Full key cycle as the final check: `c powerbox_acc_sim '{"on":true}'`, wait for
MFD, gateway and roadsense to come up, then `'{"on":false}'` and wait for the
shutdown sequence; clear with `c powerbox_acc_sim '{}'`.

## Open points

- `powerbox_hard_restart` does not reset the MCU (runs 2, 3 and 7): the loads
  glitch, the MFD Pi is re-cycled by its watchdog, uptime keeps counting.
- poco2 power-on depends on mechanical pressure on its board (run 7).
- RS485 satellites `drl` 106 and `light_sensor` 107 have never answered on the
  bench.

## Run log

| Date | Result |
|---|---|
| 2026-12-19, run 7 | Cameras removed on purpose. Powerbox fw 2.4.4 (button-line ADC): 13.96 V, 0.15 A with the main phone alone (2.1 W mean over 25 min), 0.24 to 0.28 A with poco2 idle; scan `0x20`, `0x40`, `0x76`; BMP280 24.9 °C / 985.8 hPa; fan 4215 to 4444 rpm at 100 %; relay error and fix counters 0. Relays 6, 7, 8 pass. MFD Pi reachable 56 s after power. CAN hub: panda on USB 5 s after relay 3, gateway 3.3.0 connected. Camera hub: VIA `2109:2817` on port 1-1.4 about 3 s after relay 4, gone when it opens, three cycles, nothing behind it (expected). poco2: after the owner pressed the back cover onto the board the button line went from a 6.9 s sawtooth (2 to above 3.3 V) to a steady 1.82 V and one 6 s press boots it in 35 to 40 s; clean restart down at 14 s, back at 100 s without a press; Terminus `1a40:0101` hub enumerates at boot both times, nothing behind it; 4.06 V at the phone. Earlier the same morning one power-on took three presses (346 s) and one restart needed a press. RS485: relay 5 on, +0.04 A, discovery finds no satellite: none was connected (owner). `powerbox_hard_restart` again did not reset the MCU: uptime kept counting, MFD Pi and gateway dropped. Without a GSM antenna the modem loses registration; the dashboard is then reached through a TCP proxy on the P52 (`prius-dash-proxy`, `http://192.168.0.162:8080/`, pairing link from `sudo prius-auth link --host 192.168.0.162`). |
| 2026-12-18, run 6 | RS485 rail: hold on -> relay 5 on (the backend also powers relay 3, the gateway carries the bus), draw +0.36 A; discovery finds `vfd` 110 fw 1.0.0; `drl` 106 and `light_sensor` 107 do not answer. VFD: `C`, `T` ("BENCH TEST OK") and `D` sent with `satellite_send`, jobs done, no ack recorded (visual check by the owner). poco2 USB: Terminus `1a40:0101` hub stable when hot-plugged after a reboot that had a device attached; after the next cold start of the box the port is empty again with no connect event, VBUS status `0a`: open. Genesys `05e3:0608` hub flapped (run 5). The poco2 manager stays in `unknown` for about 6 min after a backend start before it presses the button. |
| 2026-12-18, run 5 | poco2 hub: a Genesys `05e3:0608` hub is seen but **flaps**: it enumerates, the kernel logs `4 ports detected`, and it disconnects 3 to 4 ms later, about twice a second in bursts (device number past 90 in 35 min). Check with `sudo dmesg \| grep 'usb 1-1'` on poco2; a stable hub keeps one device number. |
| 2026-12-18, run 4 | Camera hub (relay 4) pass: VIA `2109:2817` enumerates on phone port 1-1.4 about 1 s after the relay closes and disconnects when it opens, three cycles; nothing attached behind it; draw +0.07 A. poco2: boots on the powerbox button in 35 to 45 s, ssh ok, VBUS boost healthy (`0x1109` = `0a`), but **no USB device behind it** (no connect event in its kernel log; in run 3 a Terminus `1a40:0101` hub was there). |
| 2026-12-18, run 3 | After the shunt wires were swapped and the box re-powered: INA219 14.0 V, +0.14 to +0.21 A idle, about +0.33 A with MFD Pi and CAN hub on; scan `0x20`, `0x40`, `0x76`. Relays 6, 7, 8 pass. MFD Pi reachable 55 s after power. CAN hub cycle pass (gateway 3.3.0 + panda back within 20 s). Camera hub relay 4 switches and reads back, nothing enumerates behind it (hub not connected). `powerbox_hard_restart` again did not reset the MCU (uptime kept counting; loads glitched, MFD Pi re-cycled by its 45 s watchdog): open. RS485 rail not run. |
| 2026-12-18, run 2 | After the harness fix: I2C scan `0x20`, `0x76`, then also `0x40` once the INA219 was reconnected. BMP280 22 °C / 999.6 hPa. Relays 6, 7, 8 pass (allow ~7 s for the read-back in the state). MFD Pi pass (reachable 55 s after power, `mfd` active, link UP, 30.9 °C, not throttled). CAN hub pass (gateway 3.3.0 back in 12 s, panda in 18 s). `powerbox_hard_restart` did **not** reset the MCU (uptime kept counting, no boot banner) although the loads glitched and the MFD Pi was re-cycled by its watchdog: open. After a warm reboot the INA219 reads 13.9 V and **-0.41 to -0.45 A: current sign reversed**. Camera hub and RS485 rail not run (RS485 hub not connected). |
| 2026-12-18, run 1 | Step 0 pass (card needed a reseat; netwatch switched off for the session). Step 1 **fail**: powerbox fw 2.4.3 linked, fan 4455 to 4489 rpm at 100 %, phone 27 to 30 °C, but the I2C scan answers on all 112 addresses, `ERROR RELAY: no PCF8574 expander`, INA219/BMP280/relays null. Steps 2 to 4 not run. |
