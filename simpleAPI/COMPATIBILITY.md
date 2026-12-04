# simpleAPI: differences to the PHP implementation

The HTTP API of the Python implementation takes the same requests and gives the same answers as the PHP one (same
parameters, same JSON structure and text format, same status codes, same MQTT commands). This file lists the
places where it is different on purpose. A difference that is not listed here is a bug.

## Changed on purpose

| Area | PHP | Python |
|---|---|---|
| Non-numeric values for `chargecurrent`, `minimal_permanent_current`, `minimal_pv_soc`, `max_price_eco`, `instant_charging_amount`, `pv_charging_amount`, `instant_charging_soc`, `pv_charging_soc`, `vehicle`, `manual_soc`, `bat_power_reserve` | `abc` became `0`, `12abc` became `12`, `7,5` became `7`, the request succeeded (`max_price_eco=abc` ended in a PHP error) | refused with `success: false` (`Invalid ... value: abc`), nothing is published. Numbers (`6.5`, `1e1`) work as before, `55.9` as SoC is truncated to `55` |
| `chargepoint_lock` | every non-empty text except `0` locked, `false` locked, too | `true`, `1`, `yes`, `on` lock, everything else unlocks |
| Single reads of booleans (`get_chargepoint_plug_state`, `..._charge_state`, `get_battery_power_limit_controllable`) | `false` was answered as `true` | the correct value |
| Analog IO output with a value that is no number or boolean | the text was published | refused |
| Several template parameters in one request (`set_chargemode` together with `chargecurrent`, ...) | the later one overwrote the earlier ones | all of them are applied |
| Wrong `username`/`password` with user management on | answered like an anonymous request (HTTP 200, no data, writes refused by the broker) | HTTP 401 |
| Reads of data the caller may not see (user management) | HTTP 200 with default values (`"Unbekannt"`, `0`), `components` empty | HTTP 403 (`Permission denied`) |
| `bat_mode`, `bat_power_reserve` | also needed a chargepoint ID (failed without any chargepoint) | global settings, no chargepoint ID |
| `auto` for counters | the lowest counter ID | the grid counter of the hierarchy (not always the lowest ID) |
| Array reads of chargepoints (`..._voltages`, `..._currents`, `..._powers`) for an unknown ID | tried the data of chargepoint 0 when the topic was missing | answer with nothing (`[]`), no fallback |

## New

Existing responses are unchanged (JSON text, value types, `[]` for empty maps, `multipart/form-data` POST). Only the new
fields below are typed correctly (numbers as numbers, `null` as `null`).

`get_home_consumption`, `get_counter_local_power`, `get_battery_state_str`, `get_battery_max_charge_power`,
`get_battery_max_discharge_power`, `get_consumer_temperatures`, `get_consumer_set_power`, `get_consumer_state`,
`get_consumer_plug_state`, `get_consumer_rfid`, `get_consumer_rfid_timestamp`, the matching fields in the `all` reads.
Totals (`total` as the ID, and the MQTT topics `.../total/...`) also for batteries (`power`, `imported`, `exported`,
`daily_imported`, `daily_exported`) and consumers (`power`, `imported`, `exported`, `daily_imported`); before they only
existed for PV and chargepoints.
Write: `set_consumer_chargemode` (`instant`, `pv`, `eco`, `stop`, `target`; ID in `consumer_nr`, default the lowest) and the MQTT
set topic `openWB/simpleAPI/set/consumer/[<id>/]chargemode`. It changes only `chargemode` in the consumer's `usage` and is
refused for consumers openWB does not control (`meter_only`, `self_controlled`). `HEAD` requests are answered like `GET`.

## Permissions with user management

- **HTTP API, like PHP:** the broker decides with the roles of the caller (`chargepoint-<id>-access`, ... as in the
  UI). The daemon itself has an unrestricted local connection, so for every request the broker is asked with the
  caller's credentials: reads must be delivered to the caller (otherwise HTTP 403), writes are published through the
  caller's own connection and refused if the broker refuses them (`Not authorized to publish ...`). The result of the
  check is cached for 30 s; it costs about 165 ms on the first request and about 20 ms afterwards.
- **MQTT set topics (`openWB/simpleAPI/set/#`), unchanged:** only the role `full-access` may publish there. The daemon
  then writes with its own connection, so whoever may use these topics may change every chargepoint.
- Open question: general simpleAPI roles (read / write), so that limited users can use simpleAPI without the roles of
  the UI?

## Removed on purpose

Agreed with the maintainer: the sign-in is openWB's own user management and nothing else.

- Without user management no credentials are needed. With it, `username` and `password` (or none, for what the
  anonymous role may see) are the normal openWB credentials, and the broker's roles apply unchanged.
- **Removed, without a migration:** API tokens (`Authorization: Bearer ...` and the `token` parameter), local users with
  password hashes, and the separate authentication configuration. They lived in the tracked file `config.php`
  (no UI, not in the wiki, reset by every update, not part of the backup), and a token had no broker identity.
  Whoever used them has to use an openWB user instead. A Bearer header or a `token` parameter is now ignored.
- **`require_https` is removed:** with user management on, openWB's "allow unencrypted access" setting is always off (the
  settings UI only offers user management then), and Apache redirects all HTTP traffic to HTTPS, simpleAPI included.
  The daemon itself only listens on `127.0.0.1`, behind Apache.
- The remaining settings (broker host and port, HTTP port) are in the tracked file `data/config/simpleapi_config.json`,
  like `simpleAPI_mqtt_config.json` before. It holds no credentials.

## Response format

Status codes, CORS headers and the JSON structure are the same. The JSON text is written like PHP's `json_encode()`
did (no spaces after `,` and `:`, `/` as `\/`, whole floats without fraction: `230`, not `230.0`), and the
`Cache-Control`, `Pragma` and `Expires` headers that the `.htaccess` added to the PHP answers are sent by the backend.
