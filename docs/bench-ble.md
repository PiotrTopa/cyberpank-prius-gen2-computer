# Bench: a BLE satellite against a laptop backend (no car)

How to run `prius-bled` and the backend on a laptop (adapter `hci0`) with a
bench keychain, enrol a BLE satellite (example: the airmate heater,
[prius-airmate-satellite](https://github.com/PiotrTopa/prius-airmate-satellite)),
and drive it through the REST API. Nothing here touches `/etc/prius`,
`/run/prius` or a serial port. Protocol and fields: [SATELLITES.md](SATELLITES.md).

Every path is a knob:

| What | Knob | Bench value below |
|---|---|---|
| keychain (car key + enrolled satellites) | `prius-satkey --dir`, `BACKEND_SATELLITE_KEYCHAIN_DIR` | `$B/keys` |
| bled control socket | `prius-bled --socket`, `BACKEND_SATELLITE_BLE_SOCKET` | `$B/bled.sock` |
| BLE adapter | `prius-bled --adapter` | `hci0` |
| transports | `BACKEND_SATELLITE_TRANSPORTS` | `ble` |
| API bind | `--api-host` / `--api-port` | `127.0.0.1:8080` |
| browser sessions / pairing links | `BACKEND_AUTH_STATE_DIR` | `$B/auth` |
| metrics DB (alerts, battery DB and odometer sit next to it) | `--db` | `$B/metrics.db` |
| no gateway serial | `--replay <empty file>` | `$B/empty.ndjson` |

Loopback is trusted by default (`BACKEND_AUTH_TRUSTED=127.0.0.0/8,::1`), so
`curl` against 127.0.0.1 needs no token.

## 0. Once: workspace and venv

```sh
R=~/projects/cyberpank-prius-gen2-computer
B=/tmp/prius-bench
mkdir -p $B && : > $B/empty.ndjson
# --system-site-packages: cryptography (Ed25519 auth) comes from the distro
python3 -m venv --system-site-packages $R/.venv-bench
$R/.venv-bench/bin/pip install -r $R/cyberpunk_computer/backend/requirements-backend.txt pyzmq
$R/.venv-bench/bin/python -c "import cryptography, fastapi; print('ok')"
```

`prius-bled` uses the system Python (`dbus-python` + `python3-gi`); check with
`python3 -c "import dbus, gi"`.

## 1. Bench car key and the satellite's provisioning blob

```sh
SATKEY=$R/POCO/rootfs/usr/local/sbin/prius-satkey
$SATKEY --dir $B/keys init
$SATKEY --dir $B/keys new airmate --transport ble \
        --caps airmate,temp,heater,usb,vin -o $B/blob-airmate.json
$SATKEY --dir $B/keys list          # airmate = 300 on an empty bench keychain (301 on the car)
```

The caps are signed into the certificate. The dashboard shows the heater card
for nodes with a UI manifest: firmware ≥ airmate-sat-0.4 names it in its
session-once `ui` key (`airmate@1`), older firmware gets it through the
`airmate` cap (docs/SATELLITES.md, UI manifests and history). Check with
`curl -s http://127.0.0.1:8080/api/v1/state | grep -o '"manifest":"[^"]*"'` once the backend runs.

The satellite pins the car's BLE address. On the bench the laptop adapter plays
the car, so give the satellite that address:

```sh
bluetoothctl show hci0 | head -1            # "Controller AA:BB:CC:DD:EE:FF ..."
cd ~/projects/prius-airmate-satellite
tools/blob2header.py $B/blob-airmate.json --car-addr AA:BB:CC:DD:EE:FF
shred -u $B/blob-airmate.json
# then build + flash as in that repo's README
```

## 2. Start prius-bled (root: it owns the adapter through BlueZ)

```sh
sudo python3 $R/POCO/rootfs/usr/local/sbin/prius-bled --adapter hci0 \
     --socket $B/bled.sock --verbose
```

The socket is created root-owned with mode 0660; let the backend (your user)
connect:

```sh
sudo chown $USER $B/bled.sock
```

(The backend retries the socket with backoff, so it may start first.) Ctrl-C /
SIGTERM makes bled unregister everything and restore the adapter's `Pairable`.

## 3. Start the backend

```sh
cd $R
BACKEND_SATELLITE_TRANSPORTS=ble \
BACKEND_SATELLITE_KEYCHAIN_DIR=$B/keys \
BACKEND_SATELLITE_BLE_SOCKET=$B/bled.sock \
BACKEND_AUTH_STATE_DIR=$B/auth \
BACKEND_PANDA_ENABLED=0 \
.venv-bench/bin/python -m cyberpunk_computer.backend \
    --replay $B/empty.ndjson --no-powerbox --no-usb-hotplug --no-auto-discover \
    --api-host 127.0.0.1 --api-port 8080 --db $B/metrics.db
```

`--replay` with an empty file keeps the gateway serial port closed (the log says
`No entries found`). Look for `Satellite transport ble started` and, once bled
is up, `transports.ble.state = "advertising"`. The dashboard is at
<http://127.0.0.1:8080/#system> (served from `dashboard/dist`; `npm run build`
in `dashboard/` first).

## 4. First link: pairing window

The satellite has a certificate from the bench car key, so the car accepts it
without `satellite_enrol`. The first LE Secure Connections bond needs the
pairing window once:

```sh
API=http://127.0.0.1:8080/api/v1
curl -s -X POST $API/commands/satellite_pair_open -H 'Content-Type: application/json' -d '{"seconds":120}'
```

Power the satellite. Once the handshake is done the backend marks the node
online:

```sh
curl -s $API/state | python3 -c '
import json, sys
s = json.load(sys.stdin)["state"]["satellites"]
print(s["transports"]["ble"])
n = s["nodes"].get("300", {})
print({k: n.get(k) for k in ("online", "authenticated", "fw_version", "caps", "telemetry_ts", "last_ack")})
print(json.dumps(n.get("telemetry"), indent=1))'
```

## 5. Commands

```sh
C() { curl -s -X POST $API/commands/$1 -H 'Content-Type: application/json' -d "$2"; echo; }
C airmate_set     '{"sat_id":300,"mode":"auto","setpoint":21.5}'   # leave manual, set-point, thermostat on
C airmate_set     '{"sat_id":300,"setpoint":22}'                   # set-point only
C airmate_set     '{"sat_id":300,"usb":false}'
C airmate_set     '{"sat_id":300,"mode":"off"}'                    # local, then th:false
C airmate_set     '{"sat_id":300,"mode":"manual","heat":30,"fan":true}'   # heat and/or fan; board limits still apply
C airmate_local   '{"sat_id":300}'
C airmate_display '{"sat_id":300,"text":"HI","bright":3}'          # custom text = board manual mode
C airmate_display '{"sat_id":300,"text":"auto"}'                   # display back to the board
C airmate_status  '{"sat_id":300}'
C airmate_ping    '{"sat_id":300}'
# raw passthrough still works:
C satellite_send  '{"device_id":300,"payload":{"a":"status"}}'
```

An invalid request is refused with HTTP 400 before anything is queued
(`setpoint` outside −5..40, `th` together with `mode`, `heat`/`fan` without
`mode: manual`, …). A queued command waits up to 20 s for an authenticated
link. The satellite answers with a fresh `status` (→ `telemetry`) and an `ack`
(→ `last_ack`, e.g. `{"cmd":"set","ok":false,"err":"board timeout"}`).
After a link loss the satellite's default policy (`llp` 3) stops heating and
leaves the thermostat off (`lls` = `cooldown`/`off`): send `mode: auto` again.
`rst` (reset reason) arrives only in a session's first status; the backend
keeps it in `telemetry` (as `ver`, `llp`, `bfw` and `ui`).
The live state stream is `ws://127.0.0.1:8080/api/v1/stream`.

History of the manifest's `history: true` metrics (recorded on a new status
when a value changed, else every ≥ 10 s):

```sh
curl -s "$API/satellites/300/history?metric=t,sp,h&range=15m&res=raw"
curl -s $API/satellites/manifests | python3 -m json.tool | head
```

## Without a radio

`tests/test_satellite_telemetry.py` runs the service wiring end to end over a
fake link (real Ed25519 auth): status → telemetry, ack → last_ack, and
`mode: off` reaching the satellite as `local` then `set`.
`tests/test_satellite_manifests.py` covers the manifests (validation, `ui` /
cap resolution, history sampling, the `/satellites` routes and every manifest
control built with the real command builders).
