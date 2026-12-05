# Raspberry Pi gateway

## Modbus ownership

`serial_to_mqtt.py` is the only Modbus RTU master. Node-RED must not use a
Modbus node or open `/dev/ttyUSB0`; it sends validated commands to MQTT and
the gateway executes them on its Modbus connection.

## RS485 wiring on Raspberry Pi

The gateway uses UART0 at `/dev/ttyAMA0`: GPIO14 (physical pin 8, TXD) connects
to the transceiver `DI`, GPIO15 (physical pin 10, RXD) connects to `RO`, and
GPIO17 (physical pin 11) connects to `DE` and `/RE` tied together. Connect a
common GND and connect the transceiver `A`/`B` pair to the RS485 bus; never
connect RS485 A/B directly to Raspberry Pi GPIO. Use a 3.3V-compatible RS485
transceiver (such as MAX3485/SP3485), or level-shift the transceiver `RO`
output before connecting it to GPIO15.

GPIO17 is raised only while the UART sends a Modbus frame. The gateway flushes
the final byte then lowers it before listening for the slave response. Tune
`RS485_DIRECTION_DELAY_SECONDS` only if the transceiver needs extra settling
time; the default is one millisecond.

Telemetry is averaged over ten successful samples and published at QoS 1 to
`home/v1/<USER_ID>/<ROOM_ID>/<DEVICE_ID>/telemetry/<sensor_id>/<measurement>`
for local consumers. The gateway also publishes the existing aggregate to
`smarthome/<SITE_ID>/<GATEWAY_ID>/telemetry` so the VPS bridge and FastAPI
consumer keep working. A SQLite outbox retains each
successful sample and aggregate on disk. Ten pending samples are converted
to one outbox message atomically; that aggregate remains until the local
broker acknowledges its QoS 1 publish. Set `GATEWAY_OUTBOX_PATH` to a
persistent, writable filesystem location.

Configure `USER_ID` to the home owner's numeric backend user ID, `ROOM_ID` to
the MCU's room, and `DEVICE_ID` to a unique name you assign that MCU (for
example, `esp32-bedroom-01`). Each MCU in another room gets its own
`ROOM_ID` and `DEVICE_ID`. The MQTT username is the same as `USER_ID`; the
Mosquitto ACL uses that username to scope `home/v1` access to the owner's
topics. Give each MCU and gateway for that owner the same local broker
credentials.

The gateway reads STM32 holding registers through Modbus RTU (function 03):
registers 0-3 contain temperature, humidity, illuminance, and motion; register
4 contains light state and register 5 fan state. Temperature and humidity use a 0.1 scale.
Register 6 reports sensor-read status; the gateway omits temperature/humidity
when the DHT22 status bit is clear and omits illuminance when the BH1750 status
bit is clear, rather than averaging retained stale values. Motion is omitted
until its startup delay has elapsed (status bit 4); the bit does not diagnose
electrical sensor faults. The gateway uses the latest motion state in each
batch instead of averaging it as an analog value. The UART is 9600 baud, 8E1.
Actuator commands write registers 4-5 with function 06.
Changed states and successful command writes are immediately queued to the
same telemetry topic in the `actuators` object; regular sensor aggregates also
include both current actuator states. A command is confirmed only when the
register read-back matches the requested value. FastAPI stores these states on
the device record and broadcasts them to the dashboard over WebSocket. The dashboard
therefore follows Node-RED automatic commands as well as commands sent from
the UI, without treating MQTT publish acceptance as hardware confirmation.

The Node-RED temperature rule turns the fan on above 35°C and off below 25°C.
Sensor telemetry is averaged across ten successful reads (about 20 seconds at
the default two-second poll interval), so the rule evaluates each published
average rather than every raw sensor read. It publishes a command only when
the fan needs to change state; the subsequent Modbus register read-back is what
updates the device state in PostgreSQL and the dashboard.

## Local broker security

The Mosquitto configuration denies anonymous clients and applies
`mosquitto.acl`. Copy that ACL to `/etc/mosquitto/acl` and create the password
file at `/etc/mosquitto/passwd` with users for each home owner (the MQTT
username equals the backend `USER_ID`), `node_red`, and `vps_bridge`.
`vps_bridge` is the local identity of the bridge and its password must match
`local_password` in `mosquitto.conf`.

Set `remote_username` and `remote_password` to the VPS gateway credentials
(`MQTT_GATEWAY_USERNAME` and `MQTT_GATEWAY_PASSWORD`), and set `address` to
`MQTT_DOMAIN:8883`. The bridge validates the VPS Let's Encrypt certificate
with `/etc/ssl/certs/ca-certificates.crt`. Restrict the deployed Mosquitto
configuration to the service user because bridge credentials are stored there
in plaintext.

For example, create the password file using `mosquitto_passwd -c` for the
first user and `mosquitto_passwd` for each additional user. Do not commit the
generated password file or real credentials. The main configuration expects
the ACL at `/etc/mosquitto/acl`; install `mosquitto.acl` at that path. The
global `pattern` ACL entries apply to authenticated users and replace
`%u` with each MQTT username, so they scope `home/v1` topics to that owner
without a separate ACL entry per owner. With the checked-in read pattern, an
owner can subscribe to `home/v1/<USER_ID>/+/+/#`; the write patterns allow
publishing only to that owner's telemetry, state, and availability topics.
Add a `user <USER_ID>` section when an owner also needs the legacy aggregate
telemetry permission; that permission must use the same numeric ID as the
gateway's `USER_ID`. The checked-in `user 1` entry matches the workspace's
example gateway configuration; update its legacy aggregate rule if the
deployed backend user ID differs.

Set `USER_ID` and `LOCAL_MQTT_PASSWORD` in the gateway process environment.
For Node-RED cloud commands and the legacy aggregate rule, set
`HOME_DEVICE_ROUTES` to a JSON object keyed by device ID, for example
`{"esp32-bedroom-01":{"user_id":"7","room_id":"bedroom"},"esp32-kitchen-01":{"user_id":"7","room_id":"kitchen"}}`.
The Node-RED service account can then route each command to the room and MCU
named in the mapping. In the Node-RED editor,
set username `node_red` and its password on the `Local Mosquitto` broker
configuration node; Node-RED stores credentials separately from `flows.json`.

In ESP-IDF `menuconfig`, set `HOME_USER_ID` to the backend account's numeric
ID, `HOME_ROOM_ID` to the room containing this MCU, and `HOME_DEVICE_ID` to
a unique valid topic segment for this MCU. Then set `HOME_MQTT_BROKER_URI` to
`mqtt://<PI_LAN_IP>:1883` and enter the owner's Mosquitto password in
`HOME_MQTT_PASSWORD`. ESP32 connects to the Pi over plain MQTT without TLS
or client certificates, using `HOME_USER_ID` as its MQTT username and the
password for authentication. Its broker URI is checked to require `mqtt://`.
Sensor IDs can be set separately
for temperature, humidity, illuminance, and motion. Set all identity fields
and the broker URI before building/flashing; the identity defaults are empty.
Keep the generated `sdkconfig` local because it contains the broker password.
For the Modbus gateway, `TEMPERATURE_SENSOR_ID`, `HUMIDITY_SENSOR_ID`,
`ILLUMINANCE_SENSOR_ID`, and `MOTION_SENSOR_ID` in `.env` set its sensor IDs.

The local listener accepts connections on the Pi's network interfaces so
MCUs can connect. Restrict port 1883 to the trusted home LAN with the host
firewall; keep authentication and ACLs enabled. If Node-RED runs in a
container, configure its broker address to a reachable Pi address.
This listener uses unencrypted MQTT on port 1883; do not expose it outside the
trusted LAN, and use TLS if the local network is not trusted.

The internal Pi topic format is
`home/v1/<USER_ID>/<ROOM_ID>/<DEVICE_ID>/<telemetry|command|state>/...`.
Sensor telemetry is split by sensor and measurement, for example
`home/v1/7/bedroom/esp32-bedroom-01/telemetry/dht22-01/temperature`.
Commands use one topic per target, for example
`home/v1/7/bedroom/esp32-bedroom-01/command/fan`, with
`{"action":"turn_on","target":"fan"}` as the payload. The gateway subscribes
to its configured device's command subtree. For STM32 light control it also
accepts the ESP32-compatible
`.../command/led/control` topic with `{"state":true}` or `{"state":false}`,
then translates that command to holding register 4. `command/fan` and
`command/light` use the `action`/`target` schema. Light-mode commands are
ESP32-only; the API rejects them for STM32 devices.

### ESP32 local MQTT verification

The ESP32 connects directly to the Pi's local Mosquitto listener using
MQTT/TCP at `mqtt://<PI_LAN_IP>:1883`, with TLS disabled and authentication
required. Set `HOME_USER_ID` to the numeric owner ID; it is both the MQTT
username and the owner segment in the topic. `HOME_ROOM_ID`, `HOME_DEVICE_ID`,
and sensor IDs must be valid lowercase topic segments (letters, digits, and
hyphens). The generated `sdkconfig` contains local credentials and must not be
committed.

For MQTTX, connect to the Pi on port `1883` with MQTT username
`<USER_ID>` and its local broker password, then subscribe to
`home/v1/<USER_ID>/+/+/#`. The `pattern read` ACL grants access only to topics
whose owner segment matches that username. Telemetry uses QoS 0 and is not
retained, so a new subscriber sees only subsequent readings. Temperature,
humidity, and illuminance are published about every three seconds; occupancy
is published when motion state changes.

In the current development `main.c`, temperature, humidity, illuminance, and
motion inputs are simulated for testing. Replace the simulated inputs with
hardware sensor readings before treating these values as physical
measurements.

Cloud commands routed by Node-RED retain their 32-character hexadecimal
`command_id`. After applying a fan, light, or light-mode command, the ESP32
publishes a correlated ACK to `home/v1/<USER_ID>/<ROOM_ID>/<DEVICE_ID>/state/#`:

```json
{"device":"fan","state":"ON","value":true,"command_id":"0123456789abcdef0123456789abcdef","command_status":"confirmed"}
```

Rejected commands use `"command_status":"failed"` and include
`"command_error"`. The Pi bridge forwards these state topics to the VPS, where
FastAPI matches the ACK to the pending device command.

The example bridge is restricted to site `home-01` and gateway
`pi-gateway-01`. Its bridge client ID is `pi-gateway-01`. The bridge publishes
the legacy aggregate telemetry and alerts, plus the `home/v1` telemetry, state,
and availability topics to the VPS. It continues subscribing only to the legacy
gateway command topic. VPS commands arrive locally on
`smarthome/home-01/pi-gateway-01/command`; Node-RED validates them and forwards
them to the matching `home/v1/<USER_ID>/<ROOM_ID>/<DEVICE_ID>/command/<target>`
topic. FastAPI processes the legacy aggregate telemetry, individual ESP32
`home/v1/.../telemetry/<sensor_id>/<measurement>` readings, and
`home/v1/.../state/#` ACK topics. Individual ESP readings are normalized to the
backend sensor types (`occupancy` becomes `motion`) before persistence and
WebSocket broadcast.

If `SITE_ID` or `GATEWAY_ID` changes in the gateway environment, update the
bridge topic mappings, local ACL, Node-RED flow, and VPS Mosquitto ACL together.

## Run

Install the packages in `requirements.txt`, configure the environment above,
install the Mosquitto config/ACL at the paths referenced by
`mosquitto.conf`, then run:

```sh
python serial_to_mqtt.py
```

Make sure the OS account running the gateway can access the RS485 device and
write to the outbox directory.

For a native Mosquitto installation, keep `persistence_location` in the
distribution's main config only; this drop-in intentionally does not set it.
For a container deployment, define the container persistence path in the
container's main config and ensure it is configured only once.
