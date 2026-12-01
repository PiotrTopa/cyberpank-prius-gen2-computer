# MFD main screen: scene and status strip

The centre column of the main screen (`ui/screens/main_screen.py`, page 1) shows the car when it is
parked and the road when it drives. Code: `cyberpunk_computer/ui/scene/`. Tests:
`tests/test_mfd_scene.py`. Demo: `python -m cyberpunk_computer.ui.scene.demo`.

| | |
|---|---|
| ![Night drive on a left curve with a lead vehicle](images/mfd_curve_night.png) | ![Parked with doors and hatch open](images/mfd_parked_doors_open.png) |
| Driving: road, lead vehicle with distance and time gap, signs in the top line, status strip | Parked: the car with the open doors and hatch |

Headless renders of the demo timeline (`--shots DIR`), scaled 4×.

## 1. Hardware it is built for

| Fact | Value | Consequence |
|---|---|---|
| Panel | 480 x 240, 60 Hz progressive, analog RGBS through a VGA666 resistor DAC (`docs/MFD_VIDEO_TIMINGS.md`) | everything is laid out in native pixels |
| Colour | RGB666 (64 levels per channel), per-channel skew on edges | no anti-aliasing: text, lines and polygons are 1-bit; the only soft pixels are stepped lamp halos |
| Fonts | Terminus from 14 px (even sizes), 04B03 below (`ui/fonts.py`) | read-outs are Terminus 14/16/28, labels 04B03 8 px; sign pictograms are drawn, not typeset |
| CPU | Pi Zero 1.3, one ARMv6 core; a full frame (all panels + push to the framebuffer) costs about 20 ms | frames are rendered only when something changed (section 10); the scene is a cached surface, re-drawn at most 10 times a second and only while it changes |
| Start-up | UI start time is a known problem | `ui/scene` is imported and built after the first frame is on the glass (`MainScreen.scene_page`), not at start-up |

## 2. Layout (centre column, x 120..359)

```
y   0 ┌────────────────────────────┐
      │ scene, 238 x 216           │  parked: the car   driving: the road
y 217 ├──────────┬──────────┬──────┤
      │ CRUISE   │ HV power │ dots │  strip 194 x 21 + page dots 44 px
y 240 └──────────┴──────────┴──────┘
```

The side panels (AUDIO, AMBIENT, ENGINE, CLIMATE, LIGHTS, BATTERY) and page 2 are unchanged; the
strip is shown on every page. The link LED stays in the top-right corner of the scene.

Backend link: when no envelope (state, event or the backend's idle heartbeat) has arrived for
more than 4 s (`MainScreen.LINK_LOST_S`; state comes at about 1 Hz), `NO LINK` appears in
Terminus 14 amber left of the link LED and the LED turns red, on every page; the picture behind
it is the last one received. It clears with the next envelope. Before 2026-11-17 the LED showed
only the gateway state from the last snapshot, so a dead link left a live-looking picture. The
client heals the link itself (ZMTP heartbeats, then a socket rebuild after 10 s of silence,
`frontend/client.py`); the backend restarts `mfd.service` as a last resort when the awake board
holds no ZMQ connection for 180 s (`backend/mfd_power.py`, `BACKEND_MFD_FRONTEND_RESTART_S`).

The look is "quiet road": the road and the lead vehicle dominate, the scenery is a faint band over
the horizon, and secondary information appears when it matters. How much is shown is set in one
place, `ui/scene/tuning.py` (section 12).

Scene HUD while driving (all on the scene surface):

| Place | Content |
|---|---|
| top line, y 3..29 | the signs. From the left: warning signs ahead, nearest first, each followed by the expected distance in metres (default: up to three, within 400 m). Right-aligned against the limit: the rules in effect (default: up to six; as many as fit, `+n` for the rest); a small pointer under a rule that binds one side of the road. Then the ego traffic light as a three-lamp signal with its distance in metres, the speed-limit sign and the link LED |
| speed | not shown in the scene (the car has a speedometer). `show_speed` brings back speed (Terminus 28, `display_speed_kmh`), `km/h`, gear and the green `SET nn` chip top-left (`nn` in speedometer units, section 6.9); the signs then move to a row at y 33..52 |
| bottom-right | the `RDR` button (34 x 22, touch zone 46 x 33) that switches to the radar view (section 6.8); left of it the lane boxes: one per lane seen, the own lane lit (only when a neighbouring lane is seen; section 6.4) |
| bottom-left | chip `HIGH` while the high beam is on (all lamps with `lamp_chips = all`), above it the perception status (nothing when live) |
| from the map (section 6.5; only with a usable map) | top-left, before the warnings: the next speed limit as a dashed ring with its distance; under the link LED a 5 x 7 pin (amber on dead reckoning); beyond the camera's 100 m the road up to the horizon; bottom-right the lane boxes from the map's lane count; bottom-left the tunnel exit distance |
| on the road | lead vehicle with target brackets and its distance (whole metres with a 0.3 m hysteresis: the number changes when the value is 0.8 m from it); under it the time gap when shorter than 2.5 s and the closing/opening speed in km/h with an arrow from 5 km/h |

Rules and warnings stay for 4 s after the feed stops carrying them (`sign_hold_s`; the feed drops
its `signs` key 3 s after roadsense's last `rules` message), never while roadsense is off.

Status strip (`scene/powerbox.py::StatusStrip`, 194 x 21):

| x | Content |
|---|---|
| 0..71 | **Cruise slot.** Caption `CRUISE`; the state in Terminus 14 (`--` nothing known, `OFF` main switch off, `READY` main switch on, `ON` engaged, green); the set speed in Terminus 14 in speedometer units (section 6.9; `--` when unknown; the memory speed dim with a bar over it when only that is known); three gap bars at x 64..72 drawn only when a gap setting exists |
| 76..138 | Caption `HV kW`; the HV battery power in Terminus 14 (green while charging); `ICE` / `CHG` / `EV` in Terminus 14 |
| 140..176 | 18 history bars (1 px + 1 px gap, discharge up in cyan, charge down in green, +-25 kW, time base = `display.power_chart_time_base`, 60 s by default) |
| 180..191 | SOC as the 8 segments of the factory gauge |

The strip is the stopgap for the power read-out until the VFD satellite shows it; the BATTERY panel
keeps the numbers.

![Status strip with the cruise engaged at 50 km/h](images/mfd_cruise_active.png)

*Cruise slot `ON 50`, HV power with `ICE`, history bars and the SOC segments.*

CLIMATE box: the three indicators are LED keys (`ui/widgets/led_keys.py`): an original 1-bit
pictogram with a dash under it that is amber when on. A/C = snowflake, AUTO = the word (as on the
car's key), intake = a car with the air looping inside and the dash lit for recirculation, a car
with an arrow entering at the nose and no dash for fresh air.

LIGHTS screen (`ui/screens/lights_screen.py`, opened by a tap on the LIGHTS box): left the car model
lit from the real lamp state (`POS` / `LOW` / `HIGH` / `FOG` chips under it) and what the camera
recommends (`vision.lights_recommended`, reason, confidence); right the stored settings as tiles:
mode (three 74 x 44 tiles), BiLED (three 74 x 40 tiles, brightness keys 44 x 36 in steps of 10 with
PWM), DRL (236 x 40). One tap per setting; the encoder path is unchanged. The settings are persisted
values only (no command exists for them), and each control panel says `STORED ONLY`.

CLIMATE screen (`ui/screens/climate_screen.py`, opened by a tap on the CLIMATE box; data and
commands through `state/climate_model.py::ClimateController`, AVC-LAN only): a cabin view.

| Area | Content | Touch target |
|---|---|---|
| header | `< BACK` key, title, `NO AVC` / `STALE` flag in amber, outside temperature (inside temperature only if a value exists; it is not on the bus) | BACK 62 x 21 (hit zone 74 x 27) |
| left | set temperature in Terminus 32 (0.5 degree steps; `OFF` / `--` as the model says) between a `+` and a `-` key; fan level text and seven growing segments over a `-` and a `+` key | temperature keys 116 x 44, fan keys 56 x 46 |
| centre | the NHW20 in side view as an X-ray (nose left, cropped to the cabin): seat, occupant, dashboard. Air streams as moving chevrons for exactly the outlets of the reported direction (`face`, `face_foot`, `foot`, `windscreen_foot`, `defrost`), more and faster with the fan level, bright cyan with A/C on and warm without; the intake as an arrow entering at the cowl (`FRESH`) or an amber loop in the cabin (`RECIRC`); amber heat marks on the windscreen (front defrost) and at the rear glass (rear defogger). `SYSTEM OFF` / `NO CLIMATE DATA` instead of streams | (picture only) |
| under the cabin | the four outlets as tiles: FACE, FACE FEET, FEET, FEET SCRN | 55 x 46 each |
| right | AUTO, A/C, intake (FRESH / RECIRC), OFF, FRONT (defrost), REAR (defogger) as single-tap tiles with an amber LED dash when on | 56 x 66 each |

![Climate screen: 21.5 degrees, fan 7, face and feet, fresh air, A/C on](images/mfd_climate.png)

Behaviour: everything is drawn from `ClimateController.view()` each frame. AUTO tapped while in AUTO
leaves it through the controller's "manual" mode (the car has no AUTO-off key); OFF tapped while off
switches back on in AUTO. Without a climate status no state is drawn and the tiles carry no LED dash;
FRONT and REAR are disabled (dim) while the status is missing or stale, because they are blind
toggles. The encoder walks the eight controls (temperature, fan, mode, A/C, intake, direction, front
defrost, rear defogger; the read-outs are not stops) and its focus is a double outline (amber while
editing) that appears with the first encoder event and disappears with a touch. The cabin picture
is rendered once; per frame the screen draws the streams (at most about 20 chevrons) and the tiles
with cached text: 0.25 ms on the desktop, about 17 ms on the Pi Zero.

Side panels: original width, purple background and type sizes. Two tunables touch them: `side_ticks`
(5 px bright corner ticks at rest, the motif of the lead's target brackets; focus and edit accents
unchanged) and `ambient_panel` (`plain` = empty as originally; `level` = the mode in Terminus 14 and
the brightness as a 10-segment bar; there is no colour picker).

## 3. Art direction

Vector-scan arcade: black background, near-black flat fills, 1 px lines in three brightness tiers of
the VFD cyan, a violet floor grid, amber for anything open or warning, red for tail and stop lamps.
The car is an original low-poly model of the NHW20 (`scene/model.py`): 13 cross-sections lofted from
the car's dimensions (4450 x 1725 x 1490 mm, wheelbase 2700 mm), 98 body faces, doors and hatch as
hinged parts, lamp lenses and wheel arches as decals. Hidden surfaces need no depth buffer: the
closed body is drawn with back-face culling, wheels and open parts are ordered around it by the side
the camera is on. Silhouette edges are bright, shut lines and creases dimmer.

What the references show, and what was taken from them: driving visualisations of the Tesla kind put
the own car at the bottom centre seen from behind and above, lane lines and road edges as vectors,
the vehicle ahead as a drawn model (coloured by how much it matters), other traffic, cones and
pedestrians as models, traffic lights as a three-lamp signal, the speed limit as a sign, and the
speed at the top. Adopted here: the same composition, the ego lane filled, road edges in a second
colour, the lead vehicle as a drawn rear view with target brackets and a distance read-out, a
three-lamp signal, a European limit sign, speed top-left. Not adopted: realism. The floor grid, the
striped sun and the skylines are 80s arcade; the depth scale is logarithmic (section 5).

## 4. States

`scene/director.py` (pure Python) decides; the renderer only reads it.

| State | Condition | Picture |
|---|---|---|
| Parked | not moving, and gear P, or a door open, or power off (neither READY nor ACC/IG); also while reversing. A stop in D / N / B in traffic keeps the road view (owner, 2026-11-16; before, the view closed after 2.5 s standing) | three-quarter view of the car on a grid pad; gear, `READY`/`ACC`/`OFF`, `ICE`; chips for the lamps that are on; lit lamp lenses with halos |
| Doors | per door, 0.55 s swing | the door opens on the model with an amber outline; `OPEN DRIVER PASSENGER ...` at the bottom; `DOORS CLOSED` only when the state is known |
| Rear group | only the shared "rear door or back door" bit is set | both rear doors and the hatch ajar (34 %) in amber, text `REAR/BACK`: one of them is open, the car does not say which |
| Opening | real speed >= 3 km/h in a forward gear | 1.3 s camera swing from the three-quarter view to the chase view, the pad opens into the road |
| Driving, road live | roadsense running, scene data younger than 2.5 s | ego lane filled, lane lines (ego pair bright and 2 px, outer pair dim, below probability 0.3 not drawn), road edges violet, lead vehicle with distance (time gap and closing speed when they matter; stop lamps lit when it decelerates harder than 1.5 m/s2), objects, traffic light, limit sign, sign row, scenery band by place / light / weather; the planned path as chevrons with `path_chevrons` |
| Driving, road stale | scene data 2.5..7 s old | lanes frozen and dimmed, no lane fill, no lead vehicle, no objects, `SIGNAL LOST` blinking |
| Driving, signal lost | road data was live and is now older than 7 s | floor grid only, `NO SIGNAL` blinking |
| Driving, no road data | roadsense running, no scene data received yet (stack starting, scene feed off) | floor grid only, `NO ROAD DATA` (steady, dim); limit sign and traffic light from the health mirror still show |
| Driving, vision off | roadsense not running | floor grid only (a floor line runs under the car: never a fake lane), `VISION OFF` |
| Driving, camera not believable (lane L44) | fresh scene data, but chris-integrator holds the camera not believable (scene `vis.ok` false: `view.integrity` / `lanes.valid` false, held 5 s) | floor grid only: no lanes, no lead, no road users, no path, no traffic light (an empty road would look like a clear road); `CAMERA UNSURE` chip, steady, in the quieter amber (`orange`), no blinking. The integrator's reason (`vis.why`) is not drawn (logs, the alert inputs) |
| Driving, lead unknown (lane L44) | road live and the camera fine, but the lead is not known (`lead_unknown`: the lead topic said `valid: false`, held 5 s, or aged out while road frames still come) | lanes as usual, no vehicle; `LEAD ?` chip, steady, dim. Not the same as "no lead" (no chip) |
| Closing | standing and in P, power off, or a door open | the swing in reverse |

Rules that hold in every state: nothing is drawn for data that is not there (no lead in the scene
= no vehicle; unknown doors = no door text; unknown lamps = dark lenses); a short stop keeps the
road view; the speed shown is `display_speed_kmh` (the speedometer value), and so are the cruise set
and memory speeds (converted, section 6.9); motion and the time gap use the real speed.

Lead vehicle colour: cyan at a time gap >= 1.5 s, amber below, red below 0.8 s (information only;
nothing acts on it). The limit digits turn amber more than 3 km/h above the limit.

Speed limit source (2026-11-15): the map layer's fused limit (scene `map.limit`, section 7.2) when the
map is usable: `map.ok` true, not `map.syn` (synthetic drive or its residue) and `map.in.gnss` not
`synthetic`, and a limit is there. Otherwise the vision limit exactly as before (scene `limit`, then the
health mirror). roadsense's fusion order is: a sign the camera reads (`sign`), held by the map until the
next real junction, a third tagged limit, a built-up boundary or 5 km (`sign_held`); then the tagged map
limit (`map`); then the implicit statutory limit (`map_implicit`); then the vision default
(`vision_default`). Tunable `map_limit` (default true; false = the camera-only limit).

The limit sign shows where the value comes from (`SceneRenderer.limit_style`):

| Source | Ring | Digits |
|---|---|---|
| `sign`, `sign_held` (a sign the camera read), and every vision source other than `default` | thick red, 3 px | normal |
| `map` (tagged `maxspeed`, no sign seen) | two thin red rings, 1 px with a 1 px gap | normal |
| `map_implicit`, `vision_default`, `default`, `unknown`, or confidence below 0.35 | thin dim red, 1 px | dim |

Digits turn amber more than 3 km/h above the limit whatever the source. Demo shots `limit_sign_held`,
`limit_map_tagged`, `limit_map_implicit` (section 11).

## 5. Chase-view geometry

Camera 8.5 m behind and 5.2 m above the car, looking at the ground 10 m ahead, focal length 196 px;
the horizon is at y 66, the car's tail at y 208. True perspective would squeeze 30..100 m into a few
pixel rows, so distances ahead are remapped: the inverse camera depth falls linearly with
`log(1 + r / 1.92)` from the nose (1:1 scale there) to a displayed depth of 48 m for the 100 m line
(`render.compress`):

| Distance ahead | Row (y) | Width of a 1.8 m vehicle |
|---|---|---|
| 5 m | 146 | 26 px |
| 10 m | 135 | 23 px |
| 30 m | 114 | 16 px |
| 60 m | 100 | 11 px |
| 100 m | 89 | 9 px (floor of the drawing) |

The road centre line is scaled back to where true perspective puts it, so curves keep their shape;
widths (lanes, vehicles) keep the displayed scale. Because this camera looks straight down the road,
a ground point's row and scale depend on its distance only and its column is linear in the lateral
offset: lane points need no projection (`SceneRenderer._row`, `_xs_table`).

## 6. Data inputs

`scene/inputs.py::read_inputs(state)` is the only place that names state fields. Unknown reads as
`None`.

| Scene input | Source today |
|---|---|
| speed for display | `vehicle.display_speed_kmh`, else `vehicle.real_speed_kmh` |
| motion, time gap | `vehicle.real_speed_kmh` |
| gear, READY, ACC | `vehicle.gear`, `vehicle.ready_mode`, `powerbox.acc_on` or `vehicle.acc_on` |
| ICE flag | `vehicle.ice_running`, forced off by `vehicle.ice_stopped` |
| driver / passenger door | `bean.decoded["driver_door_open"]`, `["passenger_door_open"]` |
| rear group | `bean.decoded["rear_door_open"]` (one bit for rear-left, rear-right and back door) |
| any door | `bean.decoded["any_door_open"]`, `["door_open"]`, `dynamics.door_open` when set |
| low beam, tail (position), front fog, high beam | `bean.decoded["lamp_head" / "lamp_tail" / "lamp_fog_front" / "lamp_high_beam"]`, else `dynamics.low_beam / parking_lights / fog_front / high_beam` |
| stop lamps | `vehicle.brake_switch`, else `vehicle.brake_pressed > 0` |
| cruise engaged, main switch, set speed, resume speed | `vehicle.cruise_active`, `.cruise_main_switch` (None = unknown), `.cruise_set_speed` (while engaged), `.cruise_memory_speed` (the resume speed, kept after a cancel) — `io/cruise_fusion.py` from 21D3, BEAN 62:C8 and CAN 0x5C8 / 0x120, verified on the 2026-11-16 cruise drive ([BEAN_SIGNALS.md](BEAN_SIGNALS.md) §1). The state holds true km/h; `SceneInputs.cruise_set_kmh` / `.cruise_mem_kmh` are in speedometer units (section 6.9) |
| cruise gap setting | `vehicle.cruise_gap` / `.acc_gap` if a state ever has one (none today) |
| HV power, SOC | `energy.battery_power_kw`, `energy.battery_soc`, bars from `avc.battery_bars` else `dynamics.soc_bars` |
| roadsense running | `roadsense.state == "running"` and `roadsense.api_ok` not False |
| speed limit, ego traffic light, place / light / weather | the scene mapping (the ego light from its display block `vw` when roadsense sends it, section 7.4), else `roadsense.health["speed_limit" / "lights" / "env"]` (refreshed every 5 s). The health mirror's light is used only while no scene arrives at all: while the feed is live a scene without a light means no light (before 2026-11-18 the mirror's up to 5 s old light was drawn then, 14 % of the frames with a light on the 2026-11-17 drive) |
| lanes, edges, planned path, lead vehicle, rules in effect, warnings ahead | the scene mapping only (section 7), from the backend feed `backend/roadsense_scene.py` |
| objects | the scene mapping only; roadsense provides none yet (section 8.2) |

Explicit per-door fields are read first if a state ever has them (`door_fl_open`, `door_fr_open`,
`door_rl_open`, `door_rr_open`, `hatch_open` / `back_door_open` on `state.body`, `dynamics` or
`vehicle`): a full door swing then replaces the ajar group.

### 6.1 Headlamps on the road (`render._draw_beams`)

| Lamp state | Road view | Parked view |
|---|---|---|
| off | nothing | dark lenses |
| position (tail lamps without low beam) | nothing on the road; tail lamps red; chip `POS` | small marker glow in the headlamp; chip `TAIL` |
| low beam | hatched fan 46 m long, 0.8 m growing to 2.7 m half-width, with the cut-off: the left half ends at 70 % of the reach | fan 3.4 m long off the nose, lit lens with halo |
| high beam | fan 112 m long, up to 4.6 m half-width, brighter, no cut-off | fan 6 m, larger halo |
| front fog | short wide fan, 13 m long, up to 6.2 m half-width, green-yellow, under the others | fan 2.4 m |

A fan is an outline with a bright end line (`beam_style = outline`, the default); `hatch_light`
adds every other row of the road inside it, `hatch` every row at full brightness, `off` draws no
fan. It is fixed to the car (it does not follow the road), so in the road view each kind is one
cached sprite.

### 6.2 Scenery (`scene/scenery.py`)

The road view's backdrop, roadside and weather follow roadsense's environment labels. Vocabulary
(roadsense `models/envd-classes.json`, `tools/envd/prompts.py`; passed through unchanged by the
feed and by the health mirror):

| Group | Labels |
|---|---|
| place | `highway`, `city_street`, `residential`, `rural_road`, `forest_road`, `tunnel`, `parking_lot`, `underground_parking`, `gas_station`, `bridge` |
| light | `day`, `dusk_dawn`, `night` |
| weather | `clear`, `overcast`, `rain`, `snow`, `fog` |

![Forest road by day](images/mfd_forest_day.png)

*`forest_road`, `day`, `clear`: tree rows on the horizon band and at the roadside.*

| Place | Backdrop (above the horizon) | Roadside (streams past with the distance driven) |
|---|---|---|
| (unknown) | bare ridge | none |
| `highway` | low hills, a power line on lattice pylons | marker posts every 25 m, white reflector left, red right |
| `city_street` | skyline of slabs and a stepped ziggurat; lit windows, mast lights and neon signs at dusk and night | none |
| `residential` | houses with pitched roofs, trees; lit windows at dusk and night | none |
| `rural_road` | two mountain ridges, lone trees | marker posts |
| `forest_road` | a solid far tree line and two rows of tiered conifers, opening over the road | tiered conifers beyond both road edges (one row; a second, farther row with `roadside = normal`) |
| `bridge` | suspension towers, main cables, hangers | marker posts joined by a rail |
| `parking_lot` | parked cars along the far edge, light masts | painted bays every 5 m on both sides (`roadside = normal` only) |
| `gas_station` | canopy with lamps, pumps, price pylon | none |
| `tunnel` | none (no sky): arch frames every 10 m, wall and ceiling lines, a lamp row on each wall | the frames themselves |
| `underground_parking` | none: low ceiling beams, four pillar rows, strip lights | the frames themselves |

| Light | Sky |
|---|---|
| `day` | sun with rays, vector clouds, blue scan-line glow over the horizon; skyline in grey-cyan outlines |
| `dusk_dawn` | striped sun on the horizon, afterglow bands, magenta glow; violet skyline, some windows lit |
| `night` | stars, crescent; dark violet skyline, windows and lamps lit |
| (unknown) | nothing in the sky; violet skyline |

| Weather | Effect |
|---|---|
| `clear` / unknown | as above |
| `overcast` | cloud deck instead of sun, moon and stars |
| `rain` | cloud deck; slanted streaks falling over the scene (10 redraws a second also when standing) |
| `snow` | cloud deck; flakes drifting down |
| `fog` | cloud deck; a dithered band over the far road and the foot of the skyline |

By default the backdrop is drawn at 40 % brightness and only its lowest 34 rows are kept
(`scenery_brightness`, `scenery_band_px`), rain and snow at half density and 45 % brightness, the
floor grid at 45 %, tunnel frames at 60 %.

All of this is decoration that states a label; detected things arrive as `objects`. A label outside
the vocabulary draws the neutral variant. The backdrop pans up to 40 px with the lateral position of
the road's far end. Roadside scenery, weather and the enclosed places are drawn in the open road
view only (the parked view stays static).

### 6.4 Lanes

roadsense gives four lane lines (far-left, left, right, far-right), each with a probability, and two
road edges. The own lane is the surface between the left and right line (bright 2 px lines, filled).
A neighbouring lane is drawn on a side (its surface in a second, darker tint, its outer line at
mid brightness, and a box in the lane indicator) when the outer line of that side has a probability
of at least `lane_neighbour_min_prob` (0.5) and lies 2.3..4.8 m from the ego line 10 m ahead (so a
kerb or barrier line is not taken for a lane). `lane_neighbours` and `lane_indicator` switch the
surfaces and the boxes.

What the data cannot say, and the picture therefore does not: more than one neighbour per side
(with four lines "three lanes, the car in the left one" looks like two lanes); the total number of
lanes; and whether a lane to the left carries oncoming traffic. The neighbour lanes are drawn as
lanes without a direction. Requests to roadsense for these are in section 8.2.

### 6.5 Map layer: ambient information (`scene/mapinfo.py`, `scene/maplayer.py`)

![Map layer in a tunnel: exit in 640 m](images/mfd_tunnel_exit.png)

*In a tunnel the map knows: the portal pictogram and the exit distance bottom-left, lamp rows on the walls (synthetic drive).*

Built 2026-11-15. `mapinfo.parse_map` turns the scene's `map` block (section 7.2) into `SceneInputs.map`
(None unless usable), `mapinfo.MapDirector` (`SceneDirector.map`) decides what is shown over time,
`maplayer.py` draws it. Usable is the rule of the speed limit (section 4): `ok`, not `syn`, `in.gnss` not
`synthetic`. Without a usable map nothing of this section is drawn and the picture is byte-identical to
the vision-only one (tests `test_without_a_usable_map_the_picture_is_the_vision_only_one`, demo shots
`map_synthetic_ignored` = `map_none`).

Gates that hold for every element:

| Gate | Rule | Tunable |
|---|---|---|
| match confidence | average of `conf` over about 3 s (a quarter of each new message) must reach 0.55; elements go when it falls under 0.40 (0.7 / 0.55 before 2026-11-18: on the recorded drives the average stayed under 0.7 half the time; roadsense since its lane L20 reports the confidence of the road, which no longer dips at every side road). roadsense itself uses the map from 0.5 per message | `map_min_match` |
| short dropout | when the block is missing or unusable the last one is kept for 2.5 s, its distances shrinking with the distance driven; then everything goes at once | `map_hold_s` |
| stalled feed | a block that does not change for 3.5 s while the car drives is dropped and does not come back until it changes (standing still it may repeat) | fixed |
| road picture | elements exist only while the road picture is live (section 4): a stale feed carries a stale map | fixed |
| position accuracy | distances and the far road need `pos.hacc` of at most 20 m | `map_max_hacc_m` |
| between messages | the map sends 2 per second; distances are advanced by `real_speed_kmh x dt` between them and eased to each new value (a jump over 15 m is taken at once) | fixed |

Elements:

| Element | Fields | Drawn | Appears / disappears | Tunable (default) |
|---|---|---|---|---|
| map pin | `state` | 5 x 7 px outline pin under the link LED, dim cyan with a centre dot; amber without the dot on `dead_reckoning` | with any usable, trusted map | `map_mark` (on) |
| next speed limit | `ahead.limit` (`m`, `kmh`, `src`, `c`), `limit` in effect | a dashed red ring (r 12; thin and dim for an implicit limit) with the value, and the distance in Terminus 14 rounded to 10 m, first in the top line before the warning signs. Within 100 m also a small ring on a post at the right road edge, at its distance | when the change is within `map_ahead_s` (12 s) of driving, at least 150 m, at most 400 m; reported for 1 s; confidence `c` (path up to it x the limit's own) at least 0.5; value different from the limit shown. Not when first seen closer than 20 m. Goes when the map no longer reports it (passed) or 25 % beyond the window | `map_next_limit` `ahead` / `beside` / `off`, `map_next_limit_road` (on), `map_ahead_s`, `map_ahead_min_m`, `map_ahead_max_m`, `map_min_conf` |
| far road | `shape` (a point every 40 m to 600 m), `ahead.jn` | a ribbon from the far end of the camera's ego lane (100 m) to 3 rows under the horizon: rows logarithmic in the distance, columns in true perspective, width falling with 1 / distance, 80 % of the lane fill with dim edges. It ends where the most likely path stops being known: the first junction with a real side road whose path confidence is under 0.6, a roundabout (small ellipse), a dead end (bar), or 600 m. Not drawn inside a tunnel or car park | when at least 40 m beyond the camera remain and the camera's road centre agrees with the map's over the camera's range (lateral run within 8 m per 100 m + 1 m) for 1 s; fades in 0.5 s. Goes after 0.4 s of disagreement | `map_far_road` (on), `map_path_min_conf`, `map_far_disagree_m`, `map_far_max_m` |
| lanes | `lanes` (`fwd`, `back`, `ego`, `onc_left`, `c`) | the lane boxes bottom-right from the map: one per lane of the own direction (at most 5) with the own one lit, oncoming lanes (at most 2) as violet boxes with a pointer towards the car, a 3 px gap between the directions. A neighbour lane the camera sees on the left is filled violet instead of blue when the map says it is oncoming | lanes confidence at least 0.5 (off under 0.35) and a known ego lane. Since 2026-11-18 (roadsense L20, an
ego-lane filter with a probability per lane, scene `lanes.p`): an ego lane roadsense cannot name shows the
count with no lane lit, the most likely lane outlined in the own-lane colour when it holds 0.45 or more
(demo shot 83). With one lane per direction and no neighbour seen: no boxes, as before. Since L36 the boxes stay
through a drop-out of up to 1 s (`LANES_HOLD_S`), and turn arrows are drawn only with a navigation route (section 7.5). When the camera sees a lane where the map has none (left of lane 0 on a one-way road, right of the rightmost lane) the map is ignored and the camera's boxes are drawn as before | `map_lanes` (on), `lane_indicator` |
| tunnel exit | `tunnel` (`in`, `exit_m`, `src` containing `map`) | bottom-left, above the lamp chip / status: a portal pictogram and the distance in Terminus 14 (`640 m`, `1.8 km` from 1000 m). Within 100 m the tunnel frames end there and the mouth is drawn as a bright arch | only in a tunnel the map knows. On dead reckoning beyond 20 m position error the distance stays while the error is under 10 % of it (recorded 2.3 km tunnel: shown from 2.3 km down to about 350 m, then hidden) | `map_tunnel` (on) |
| road number | `road` (`ref`, `cls`, `name`) | bottom-left: the first ref as a plate (white on red for motorway / trunk / primary, black on yellow for secondary, outline otherwise), with `name` also the street name (18 characters) | off by default. When on: 8 s after the ref (or name) changed and held for 2 s | `map_road_label` `off` / `ref` / `name`, `map_road_label_s` |

When camera and map disagree: the limit sign follows roadsense's fusion (section 4); the far road hides; the
lane boxes fall back to the camera's. The other elements have no camera counterpart.

Deliberately not drawn:

| Candidate | Why not |
|---|---|
| curve ahead (`ahead.curve`), junction, roundabout, crossings / signals / stop as pictograms with distances | warnings: the alerts lane (`feat/alerts`) owns them. The far road shows the shape and the roundabout without a symbol |
| built-up state | the built-up sign is already a rule in the sign row when the camera read it; from the map alone it only explains the limit, which is shown |
| road class, bridge, toll, one-way | no decision of the driver depends on them at a glance |
| map state as text, match confidence, position source | a status display; the pin and its colour carry all of it. Numbers are on the dashboard's MAP tab |
| distance to a tunnel entry | the tunnel is visible; only its end is not |
| turn angle at the next junction, any arrow in the road picture | would read as a navigation instruction; there is no route. Since 2026-11-17 the junction itself can be shown as a schematic (section 6.6, on by default since 2026-11-18), where the most likely way on is marked and can be switched off (`map_junction_way`) |
| street name by default | 182 px for a long name in the quietest corner; the car's position is not something the driver needs told. Kept as a variant |
| a second or third limit change | one is the next decision |

Cost: section 10.3. Demo shots 55..71 and the recorded drives: section 11.

### 6.6 Junction view and the car's own traffic light (2026-11-17)

**Junction view** (`maplayer.junction`, tuning `map_junction`, **on by default since 2026-11-18**; roadsense
lane L20: on the recorded drives of 17 Nov no junction ever reached the glass, the schematic being off was
the largest single loss on the MFD side, docs/lanes/L20-ego-lane-junctions.md in roadsense). From `map_junction_m`
(250 m) before the first major junction or roundabout on the most likely path, a 58 x 58 px panel at
the left edge (x 3, y 62) shows it from above with the car coming from below:

| element | drawn as |
|---|---|
| arm that can be driven into | a line in its direction: 3 px main road (secondary and above), 2 px tertiary / unclassified, 1 px residential; a service road 1 px and dim |
| arm that cannot be entered (a one-way street towards the junction) | dashed, dim |
| the way in and the most likely way on | 3 px in the ego-lane colour, an arrow head at its end. It is the map's guess (same road number, name and class, smallest turn), not a route; `map_junction_way = false` draws all arms alike |
| control | top-right corner: a three-lamp head (signals), a triangle on its tip (give way), a red octagon (stop) |
| roundabout | the ring, the arms where they meet it, the way round it against the clock to the exit of the most likely path, that exit's number (in driving order) in the middle |
| on the ring | the same picture (it does not turn), the car as a white dot on the ring, the rest of the way to the exit |
| under the panel | the distance (as for the next limit: whole 10 m steps, `m` / `km`), and the number or name of the road the way on takes (`map_junction_name`; 8 px type, Polish letters folded to ASCII) |

Gates, all in `MapDirector`: the usable-map conditions of section 6.5 (match confidence, hold, a live
road picture, no synthetic position), the path confidence up to the junction at least `map_min_conf`
(a coin-toss path shows nothing; on the ring the picture stays), position accuracy within
`map_max_hacc_m`, or (since 2026-11-18) within `map_junction_hacc_share` (0.4) of the distance to the
junction. A weak receiver or dead reckoning then does not hide the junction: it is drawn **approximate**,
with an amber frame and `~` before the distance, whenever the position is dead-reckoned, outside
`map_max_hacc_m`, or its error is more than 15 % of the distance (demo shot 82). Junctions whose side branches are all service roads never get a view (roadsense
leaves them out). The distance counts down by odometry between map messages. Without a position
source nothing is drawn and nothing else changes: the scene is the vision-only picture.

**The car's own traffic light.** roadsense assigns the light by lane when two signal groups show
different states at once (a left-turn signal beside the one for straight on; roadsense
docs/ARCHITECTURE.md "light provider", "Lane assignment"). The screen still shows one signal, the car's:

* `light.alt` (the other group's state and side): a 7 x 15 px head with 1 px lamps, dimmed, on that
  side of the signal (`light_alt`). It says "there is another signal here, and it is not yours".
* `light.q` (roadsense marks its choice ambiguous: the two groups score nearly alike for the ego lane,
  or the only light in view hangs over another lane): an amber `?` left of the signal
  (`light_uncertain`). The state shown is still roadsense's best choice.

Demo shots 70..79 (section 11).

### 6.7 The road picture continues on the map (2026-11-17; `scene/roadgeo.py`)

The main road drawing itself shows what the road ahead is: the lane beyond the camera's reach, side roads
leaving it, a roundabout as a ring on the ground. Tuning `road_geo` (**on by default**; without a usable
map it does nothing and the picture is the vision-only one). It needs roadsense's fused road geometry
(`view.road` of roadsense api 2, roadsense docs/ARCHITECTURE.md; scene key `geo`, section 7.3), in which roadsense has
already fitted the map's geometry to the camera's lanes in the car's frame and withholds it when the two
disagree. The screen draws what it gets; the gates of the map layer (section 6.5: match confidence over
3 s, a real position, accuracy, a live road picture) apply on top. With `geo` the far road of section 6.5
is replaced; `road_geo = false` gives that far road back. The L16 schematic (section 6.6) is independent
and is on by default since 2026-11-18.

| Situation | Picture |
|---|---|
| straight road | the camera's lanes to 100 m as before (bright, 2 px); from there the ego lane continues as a ribbon in the map's style (80-90 % fill, thin dim lines) along the map's road to 3 rows under the horizon (up to 400 m) |
| a bend beyond the camera | the ribbon bends where the map's road bends, and the camera's lanes follow as the bend comes into their reach |
| junction ahead | every side road that is not a service road (those only within 60 m, dim) leaves the road at its place as a ribbon in the tint of a neighbour lane with violet edges (the road-edge colour); a road that cannot be driven into has no fill and a red bar across its mouth. Far away a side road is a line across the picture, from about 40 m a band |
| the way on is a guess | the ribbon ends at the first junction where the confidence of the most likely path falls under 0.5; a dead end ends in a bar |
| roundabout ahead | the ring lies across the road as an ellipse (road surface in the neighbour-lane tint, violet edges, the island black with a small mark), its arms as ribbons; the camera's lanes end 3 m before the entry; the ego lane's ribbon runs into the ring, round it against the clock to the exit of the most likely path and on |
| on the ring | the camera has no lane lines there: the ribbon starts at the car and follows the ring to the exit; the island's edge is on the left, the exits pass on the right; the part of the ring behind the car is cut off |
| leaving the ring | the camera's lanes come back; roadsense withholds the map part until the two agree again (about 2 s on the synthetic drive): the vision-only picture for that moment |
| turn signal (when a host feeds it; none does yet) | the side road or roundabout exit on that side is filled like the ego lane with bright edges, and the ego lane's ribbon ends at that junction (`road_geo_way`) |
| no position source, synthetic position, poor match, camera and map disagree | no `geo` block: exactly the vision-only picture (tests `test_geo_block_is_parsed_only_beside_a_usable_map`, `test_without_a_usable_map_the_picture_is_the_vision_only_one`) |

How it is drawn. A ground point (x m ahead, y m to the left) gets its row from x alone (the depth scale of
section 5 up to 100 m, logarithmic in x beyond, as the far road had it) and its column from the road centre
at that distance in true perspective plus its offset from the centre in the displayed scale: the rule the
lane points follow. The road centre is the camera's up to `geo.v` and the map's path beyond, for as long as
the path runs forward (`geo.s`: up to a ring's entry or the first turn of more than 40 degrees); from there
on the geometry is drawn rigidly. The map's part is hung on the camera's lane centre where the two meet, so
the ribbon always continues the lane. Beyond `geo.v` the lead vehicle, objects and the roadside scenery
stand on the fused centre line; marker posts and trees are not drawn beyond it.

What it does not show: lanes inside a junction, turn lanes, which lane leads to which exit (the map pack
has none of it); the ring is a circle of the mean radius of its way with a width from its lane count; the
position along the road is as good as the position (a few metres), which near a junction moves the side
roads by that much.

Screenshots: filedrop gallery `set=l17road` (synthetic drive over a made-up network, section 11.1).

### 6.8 Radar view (`scene/radar.py`; lane radar-view 2026-11-23, 360-degree scope lane radar-view-360)

A plan position display of the road users chris-integrator tracks, in the visual language of an air-traffic-control
radar scope, in place of the road view in the same 238 x 216 rectangle: the own car in the CENTRE, heading up, and
every tracked object all round it (ahead, beside, behind). The status strip, the alert banner, the side panels and
the real-speed chip under the limit are unchanged. The first version (forward-only, car at the bottom edge,
half-ellipse rings with a lateral stretch) was replaced the same day at the owner's request: "ATC-like" in the
literal sense, a 360-degree display with one scale in every direction.

Screenshots: `python -m cyberpunk_computer.ui.scene.radar_demo --shots DIR` (section 11).

**Switching** (unchanged from the first version). While the road view is fully open, a 34 x 22 px button sits in
the bottom-right corner (2 px from the edges; its touch zone reaches 10 px further left and 9 px further up, 46 x
33 px in all): `RDR` on the road view, `ROAD` on the radar view, Terminus 14. One tap toggles. The lane boxes stand
left of it (`render.BUTTON_SLOT_W`, 38 px). The choice is kept by `ScenePage.radar_on` for the session; parked the
button is not drawn and the zone is off. With the radar view chosen and no radar data (`vw.rdr`) for
`radar_fallback_s` (5 s; until then `NO RADAR DATA` on the radar view) the road view returns and the button turns
into a lit, dim `RDR` (the choice still stands); the radar view returns with the first radar frame. The touch zone
(`MainScreen._setup_pointer`, name `radar-view`) is registered after the page swipe; its geometry is in
`scene/radar_button.py`, which imports nothing heavy.

**What was taken from a real scope, and what was simplified for 238 x 216 px and 1-bit fonts.**

| Scope element | Here |
|---|---|
| round display area with a rim | a solid 1 px rim at `R_PX` (100 px) round the centre (119, 108); dark background |
| one phosphor colour, dimmer shades for the furniture | the VFD cyan: targets in the road view's cyan tiers, rim / ticks / rings / spokes in four darker teal shades; amber for persons and two-wheelers and red for obstacles / threats as everywhere on the screen |
| range rings with labels on a spoke | three dotted rings at quarters of the range, the rim the fourth; labels (04B03 8, the panels' caption font) on the lower-left 225-degree spoke, inside each ring |
| bearing ticks / compass rose round the rim | ticks inward from the rim every 10 degrees (2 px), 30 (4 px), 90 (6 px); `90`, `180`, `270` outside the rim (relative bearings: heading up); the car's heading as a filled marker over the rim at the top (the lubber line). Labels every 30 degrees were dropped: at 1x the 04B03 numerals crowd the HUD corners and the button, and "030" means nothing to a driver |
| fine cross-hair spokes through the centre | sparse dotted spokes at 0 / 90 / 180 / 270 degrees from the first ring outwards (the car's own area stays clear) |
| target position symbol | the first version's symbols by kind: vehicle a 5 x 9 box (truck / bus 7 x 13), two-wheeler a diamond, person a ring with a dot; the lead filled with the road view's target corners |
| history trail | up to 4 dots, 2 x 2 px, 0.5 s apart (`TRAIL_N`, `TRAIL_DT`), fading (60 / 45 / 32 / 22 %): where a moving seen target was **over the ground**, kept in the car frame with the odometer and shifted back by the distance driven since (`RadarView._update_trails`). A standing target has none (ground speed under 1 m/s), nor a remembered one (no new plots). The scene carries no yaw: in a turn the dots of a moving target lag sideways a little |
| velocity vector | a line to where the target is in 1 s (`LEADER_S`) at its ground velocity, from 1 m/s, at most 30 px |
| data block with a leader line | up to 5 blocks (`TAGS_MAX`). Line 1, the identifier (04B03 8): kind letter + track number (`C12`, `V5`, `P7`; `LEAD` for the lead), with `CST` for a coasting track and `MEM 6s` for a remembered one. Line 2 (Terminus 14): range in m (`~` when approximate: remembered, or sigma >= 15 %) with a caption `m`, then ground speed in km/h with one heading glyph (square standing, triangle up our way / down towards us / left / right, `?` not known). Line 3 for a threat: the time to reach it (`1.3s`). Range and speed with a hysteresis (0.3 m, 1.5 km/h). ATC blocks carry altitude and a callsign; here the second line packs range and speed side by side, the compact manner of a scope block |
| block de-confliction | eight places round the symbol, those away from the centre (the own car) first, the place used last before them (blocks do not hop); a place must lie inside the picture and clear of the placed blocks, the tagged symbols (with a threat's ring / an obstacle's frame), the own car, the range readout, the status, the limit sign and the button; first also clear of the other symbols, then allowed over them. No free place: no block (blocks never overlap) |
| block priorities | threats, obstacles, the lead, the nearest seen road user in the path ahead (+-1.6 m, not parked), the nearest person / two-wheeler within 30 m, the nearest seen target coming within 2 m of the car within 3 s (`reaches`), the nearest remembered target within 20 m (persons / two-wheelers / moving ones before parked cars) |
| conflict alert | a threat: symbol red with a ring, block text red and a red frame round the block, all flashing at 1 Hz (0.5 s on; off phase at 45-50 %); an obstacle: red with a frame, block framed, steady |
| coasting track | coasting (in a sensor's field, not seen for a moment): the same symbol at 70 %, block `CST`. **Remembered** (out of every sensor's field, carried on by its motion: with today's one forward camera everything behind and far beside the car): a dotted ghost of its symbol at 70 % falling to 35 % as its 1 sigma grows to 8 m, inside a dotted ring of that sigma (from 4 px, at most 40 px), its vector dimmer, no history, never red (`inputs.parse_scene` and the view both drop a threat / obstacle mark on it), block in grey with `MEM` and the seconds since it was seen |
| range scale readout, track count, status line | top-left `40` (Terminus 14) `M RNG`; bottom-left the number of targets (`16` + `TRK`) and under the caption how many are remembered (`6 MEM`), or the chip `NO RADAR DATA` |
| rotating sweep with afterglow | `radar_sweep` (default **off**): a line turning once in 4 s, stepped 5 times a second, with three dimmer afterglow lines, composited over the finished picture (blit of the kept picture, four lines, the targets, blocks and furniture blitted back over them: it passes under them). It costs nothing extra while the picture is redrawn anyway (driving); standing with nothing moving it adds 4-5 frames a second that would not be drawn otherwise (section 10.5). That breaks "redraw only when something changed", hence off by default. Targets brightening as the sweep passes were not done: it needs a redraw of the targets per step |
| ATC map overlays (airways, sectors), altitude, callsigns | not applicable / dropped. The planned path (dashed) and the ego lane's two lines (thin, dim) are drawn ahead as the scope's "map" |

**Scale and range.** One scale in every direction: one of 20 / 40 / 60 / 80 m (`RANGES`) to the rim at 100 px
(5 / 2.5 / 1.67 / 1.25 px/m). The range is set by what matters AHEAD: the lead, threats and obstacles (each + 4 m),
moving traffic in the path and persons near it within 3 s of driving (at least 25 m), a seen target that comes
within 2 m of the car within 3 s, and 2 s of driving. Remembered targets never widen it. A larger range is taken at
once, a smaller one after it has fitted for 4 s (`RANGE_HOLD_S`), one step at a time. At 50 km/h in town this is 40 m
(the first version showed 50 m ahead at 4 px/m; the scope shows 40 m all round at 2.5 px/m: parked rows sit 8 and 16 px
from the axis, close but apart). `Tuning.radar_centre = "ahead"` moves the centre down to row 150 at 60 and 80 m:
the rim's distance is then reached ahead (142 px), behind the picture ends at about half of it, rings are clipped
by the frame; the default is the centre, as asked.

**Data.** The radar view draws `vw.rd` (section 7.4: chris-integrator's `view.around`, every object within 85 m
all round with its track state, the lead in it) when the integrator sends it, else the first version's set
(`vw.objs` ahead and `vw.lead`). The director carries `rd` between samples like the road users
(`SceneDirector.around`, `_carry`) and counts `radar_age`.

What it does not do: no heading change of the own car in a curve (the plan turns with the car: the car frame is all
the scene carries; the history dots then lag sideways); no seen / remembered boundary drawn (the camera's field is
not in the scene; every target says by its own symbol what it is); no persistence of the choice across restarts.

### 6.9 Cruise speeds in speedometer units (`scene/speedo.py`, 2026-12-01)

The speedometer over-reads: `display_speed_kmh` (BEAN `FE:24`) is above the true speed
`real_speed_kmh` (CAN 0x0B4). The cruise ECU's set and memory speeds (`21D3` B,
`vehicle.cruise_set_speed` / `.cruise_memory_speed`) are true km/h, so before this change the strip
showed `50` while the needle held about 55. Every cruise speed the driver reads is now in speedometer
units, so the number equals the needle while the car holds it: the strip's cruise slot, the `SET nn`
chip and the SOLICITED MONITOR rows (`SET SPD`, `RES SPD`). All go through one function,
`speedo.SPEEDO.display_kmh` (`read_inputs` for the scene). The state, the alerts, the time gap and the
perception feed (`cruise_set_speed_mps`) keep true km/h. No screen takes a speed typed by the driver.

Relation (base model): `display = 1.075 x true + 1.0` km/h.

| Evidence | Result |
|---|---|
| 2026-11-13 drive: 0x0B4 (`tests/fixtures/fuel_drive_2026-11-13.csv.gz`) against `FE:24` (`docs/data/bean/2026-11-13_drive_ig_on.ndjson.gz`), aligned on the `FE:26` changes (395 of 400 match), steady samples (\|dv/dt\| < 0.5 km/h/s over 2 s, 15..52 km/h true) | least squares 1.068..1.082 x + 0.85..1.24 depending on the steadiness threshold and a 0..0.25 s lag (n = 56..184, rms 0.3..0.5 km/h); 1.075 x + 1.0 is the middle. As `tests/test_speedo.py` rebuilds it (n = 84): 1.080 x + 0.92, rms 0.4 km/h; the rounded model equals `FE:24` on 77 % of the samples and is never 2 off (1.12 x: 69 %). The "12 %" (0x0B4 = 0.891 x `FE:24`) is the through-zero ratio of the same data, dominated by town speeds: by band the ratio falls from 1.13 at 15..25 km/h to 1.10 at 45 km/h, i.e. a gain plus an offset |
| 2026-11-16 cruise drive (BEAN `FE:24` during the holds of [BEAN_SIGNALS.md](BEAN_SIGNALS.md) §1) | B 45 (SET 45, 21:20:28..21:21:15): the speedometer at 49 most of the time, 50 briefly; B 42 (21:21:21..21:23:07): 46, 47 briefly. The model at B gives 49 and 46; at B + 0.5 (the internal value is floored to B) it would give 50 and 47, and 1.12 x B gives 50 and 47. So B itself is converted |

There are no data above 52 km/h true. The MFD therefore learns the car's curve while driving: every
0.5 s of steady driving (\|dv/dt\| <= 0.5 km/h/s, both speeds known, true >= 20 km/h) adds the
residual `FE:24 - model(true)` to a 10 km/h band (running mean, window 200 samples); a band counts
after 20 samples (about 10 s). The correction at a speed is interpolated between counted bands
up to 30 km/h apart, else taken from a counted band within 10 km/h, else none (model only). Nothing is
stored: each start begins with the model.

Stability: a raw value's number is computed once and held. It is recomputed only once, when a value
first shown from the model alone becomes covered by a counted band (one step, e.g. 109 -> 110 a
few seconds into a 100 km/h cruise); further learning does not move it. The held numbers are dropped
when no cruise speed is left (main switch off, memory cleared), so the next cruise starts fresh.

Tests: `tests/test_speedo.py` (the fit from the repo data, the two cruise holds, learning, holding,
steadiness), `tests/test_mfd_scene.py` (inputs, chip, strip, solicited monitor). The demo's
speedometer (`demo.state_at`) uses the same model.

### 6.3 Signs (`scene/signs.py`)

The sign row (section 2) shows `signs.on` (rules in effect that bind the car, without the speed
limit) from the right and `signs.ahead` (warnings, nearest first, with the expected distance) from
the left. Pictograms are
19 x 19 original drawings keyed by the roadsense rule id (`api/roadsense_api/rules/pl.json`,
`effects[].id`); `--shots` writes a legend of all of them. Drawn ids:

* prohibitions: `no_overtaking`, `no_overtaking_hgv`, `no_stopping`, `no_parking`, `no_entry`,
  `road_closed`, `no_left_turn`, `no_right_turn`, `no_u_turn`, `no_turns`, `no_straight`,
  `height_limit`, `width_limit`, `weight_limit`, `give_way_oncoming`, `no_motor_vehicles`,
  `no_trucks`, `no_buses`, `no_motorcycles`, `no_trailers`;
* priority: `stop`, `yield`, `priority_road`, `end_of_priority_road`, `priority_over_oncoming`;
* information and mandatory: `built_up_area`, `living_street`, `motorway`, `expressway`, `one_way`,
  `one_way_side`, `dead_end`, `pedestrian_crossing`, `roundabout`, `mandatory_direction`;
* warnings (yellow triangle with a glyph): `roundabout_ahead`, `crossroads_ahead`,
  `side_road_ahead`, `traffic_signals_ahead`, `stop_ahead`, `level_crossing_ahead`,
  `pedestrian_crossing_ahead`, `children_ahead`, `cyclists_ahead`, `tram_crossing_ahead`,
  `animals_ahead`, `roadworks_ahead`, `slippery_ahead`, `uneven_road_ahead`, `road_narrows_ahead`,
  `two_way_ahead`, `curve_ahead`, `lane_change_ahead`, `steep_ahead`, `falling_rocks_ahead`,
  `other_danger_ahead`, `height_restriction_ahead`, `warning_other`.

Any other id is shown as a plate with roadsense's sign code in Terminus 14 (`B13`), so a rule is
never dropped. An entry roadsense marks uncertain carries an amber corner flag.

## 7. Road scene contract (backend -> frontend)

The state publish is limited to 1 Hz, too slow for a road. The frontend therefore takes the road
from a backend **event** `roadsense_scene` on the existing ZMQ event channel (the one that carries
`touch`), 5..10 Hz, latest wins (`inputs.SceneFeed`, registered in `core/app.py`). The same mapping
is also accepted as a state field `roadsense.scene` or as `roadsense.health["scene"]`; the geometry
is low-passed (0.3 s) in the director, so 1 Hz still moves smoothly (with roadsense's display channel the
director plays the samples by their frame time instead, section 7.4). Staleness is judged by `seq`
not changing, on the frontend clock.

```
{"seq": 4711,                                  # roadsense frame seq of the road message
 "x": [0, 5, 10, 15, 20, 30, 40, 50, 65, 80, 100],   # sample distances, m ahead of the camera (optional: this is the default)
 "lanes": [L, L, L, L],                        # far-left, left, right, far-right; L = {"y": [...], "prob": 0..1} or null
 "edges": [E, E],                              # left, right; E = {"y": [...]} or null
 "path": {"y": [...]},                         # the model's planned path; may be shorter than "x"
 "lead": {"d": 34.2, "y": 0.3, "v_rel": -1.2, "a": -0.4, "prob": 0.93, "kind": "car"} | null,
 "objects": [{"kind": "car|truck|bus|van|person|bike|cone|lamp", "x": 41.0, "y": -3.4, "state": "on"}],
 "light": {"state": "red|yellow|red_yellow|green|off|unknown", "d": 34.0, "y": 2.1, "flashing": false, "rel": 0.71, "agree": 2,
           "c": 0.88, "q": true, "held": true, "alt": {"s": "red", "side": "l|r"}} | null,   // c, q, held, alt: only when set (section 6.6)
 "limit": {"kmh": 50, "src": "sign|default", "conf": 0.71} | null,
 "signs": {"on":    [{"id": "no_stopping", "s": "B-36", "v": 20, "side": "l|r", "q": true}],   # <= 6
           "ahead": [{"id": "roundabout_ahead", "s": "A-8", "m": 60}]},                         # <= 3
 "env": {"light": "day|dusk_dawn|night", "place": "...", "weather": "..."},
 "map": {"ok": true, "state": "good", "conf": 0.97, ...},    # roadsense map layer + fusion, section 7.2
 "vis": {"ok": false, "why": "vision: fault: ..."},          # chris-integrator: is the camera believable (7.6)
 "lead_unknown": true}                                        # the lead is not known (not "no lead"; 7.6)
```

Units and frame as roadsense: metres, x forward, **y right** (the frontend flips it), origin at the
camera. `y` arrays are lateral offsets at the `x` distances. `v_rel` in m/s, negative = closing; `a`
in m/s2, negative = braking. `signs.on[].id` / `.ahead[].id` are roadsense rule ids, `s` the sign
code, `v` a value where the rule has one, `q` set when roadsense marks the entry uncertain, `m` the
expected distance of a warning's hazard in metres.
Every key is optional; a missing key means "not known" and nothing is drawn for it.

### 7.1 Backend feed (`cyberpunk_computer/backend/roadsense_scene.py`)

The backend reads the consolidated WebSocket `ws://127.0.0.1:8090/ws?topics=road,lights,speed_limit,env,rules,fused,map,lead,lanes,view`
(since lane L44 chris-integrator's API, before it roadsense's own; same paths, topics and shapes; on
loopback, not the backend's `/api/v1/roadsense/ws` front) with a stdlib
RFC 6455 client in its own thread and publishes `roadsense_scene` on the ZMQ PUB channel only (not
on the dashboard websocket, whose latest-only queue would let scenes displace state snapshots),
through a latest-only slot per event name (`ZmqServer.enqueue_latest_event`, compact JSON).

| Scene field | roadsense source | Conversion |
|---|---|---|
| `seq` | `road.seq` (ring frame seq of the second frame of the model pair) | as is; restarts at 1 when the camera restarts |
| `x` | not sent | the default distances above; lanes and edges are resampled to them |
| `lanes[i].y` | `road.lane_lines[i].y` at `road.lane_lines[i].x` (33 points, 0..192 m) | linear interpolation at the 11 distances, 0.01 m; null when a needed point is null (invalid model output) |
| `lanes[i].prob` | `road.lane_lines[i].prob` | 0.01; the whole lane is null below 0.2 (the screen draws from 0.3) |
| `edges[i].y` | `road.road_edges[i].y` at `.x` | as lanes; no probability in roadsense |
| `lanes`, `edges` with `lanes_src: "tracked"` | roadsense topic `lanes` (road-geometry tracker, roadsense >= 2026-11-16): `lines[i]` / `edges[i]` that are `present`, `y` at `.x` resampled; `prob` = the tracker's `conf`, never below 0.3 | replaces the two raw rows above while the topic is younger than 0.5 s: presence has hysteresis (a line no longer flickers around the threshold) and the geometry is filtered (road edges above all, which the roadside scenery stands on). Without the topic (older roadsense) the raw rows apply and `lanes_src` is left out |
| `lead` (tracked) | roadsense's api-derived topic `lead` (lead tracker, roadsense since 2026-11-15; one message per road frame) while its last message is younger than 0.5 s: `d` = `dist_m`, `y` = `lateral_m`, `v_rel` = `v_rel_mps`, `a` = `a_lead_mps2`, `prob`, `src: "tracked"`; only when set: `standing`, `departed` (true), `gap` = `time_gap_s`, `d_std` = `dist_std_m`, `ttc` = `ttc_s`, `id` = `track_id` | 0.1 m / 0.01 m / 0.1 m/s / 0.1 m/s2 / 0.01; `lead` is **null** when `present` is false (the tracker has no lead), not the raw value; `prob` is left out while the tracker coasts without a frame (the screen then takes 1). In a hold (`standing`) `d` is frozen by the tracker: the 2-3 m flip of the raw value behind a standing car is gone. `v_rel` is the rate of change of the tracked distance with the car's own speed (vehicle motion through mapd's `ego`, else the model's) |
| `lead_src` | `"tracked"` while the tracked lead is used | left out on the raw path below; the alert functions read it to know that a null `lead` means "no lead" |
| `lead_departed` | `lead.departed` while `present` is false | true only then: the lead pulled away and was lost while the car stood; the cue outlives the track (up to 8 s in roadsense). For the alerts' lead departure |
| `lead.d`, `lead.y` (raw, fallback) | `road.leads[0].x[0]`, `.y[0]` (the "now" hypothesis; m from the camera, y right), only from a roadsense that never sent a `lead` message on this connection (since L44 a stalled or invalid tracker gives `lead_unknown`, never the raw value; section 7.6) | 0.1 m / 0.01 m |
| `lead.v_rel` (raw) | `road.leads[0].v[0] - road.v_ego` (else `- road.pose.vx`) | 0.1 m/s; both are the model's own estimates, so the car's speed is not mixed in |
| `lead.a` (raw) | `road.leads[0].a[0]` | 0.1 m/s2, the model's estimate; the screen lights the lead's stop lamps at -1.5 or below |
| `lead.prob` (raw) | `road.leads[0].prob` | 0.01; `lead` is null below 0.3 (the screen draws from 0.5) |
| `path.y` | `road.plan.y` at `road.plan.x` (33 points along the planned trajectory) | linear interpolation at the 11 distances, cut where the plan ends (short at low speed); left out when the plan is unusable |
| `lead.kind` | not provided | not sent: the screen draws a car |
| `objects` | not provided | not sent |
| `light` | `lights.ego` (api annotation): `state`, `dist_m`, `lateral_m`, `flashing`, `relevance`, `agree` | `d` = `dist_m` (housing-size estimate, about +-30 %), `y` = `lateral_m`: offset from the planned path, not from the camera; `rel` / `agree` for the alert log (ALERTS.md); null when no light is relevant. From roadsense's lane assignment (2026-11-17): `c` = `assign.confidence`, `alt` = the other signal group while two groups disagree (`s` = its state, `side` = first letter of `assign.alt.side`), `q` when `ego.amb`, `held` when the state is a held one (up to 1.2 s old) |
| `limit` | `speed_limit.limit_kmh`, `.source.kind`, `.confidence` | `{"kmh", "src", "conf"}`; null when the limit is unknown |
| `signs.on` | `rules.in_effect[]` with `applies_to_car` not false, without `id: speed_limit` | `id`, `s` = `sign` (8 characters), `v` = `value`, `side` = first letter of `side`, `q` when `uncertain` is not empty; first 6 |
| `signs.ahead` | `rules.ahead[]` (already nearest first) | `id`, `s`, `m` = `expected_in_m` rounded; first 3; `signs` is null when both lists are empty |
| `env` | `env.light/place/weather.label` | the labels as roadsense sends them, no mapping (vocabulary: section 6.2) |
| `map` | `fused` (api-derived, ~2/s) plus `map.input` (mapd, 2/s) | section 7.2 |

Rate and staleness:

* one scene per new road frame, at most 10 per second (`BACKEND_ROADSENSE_SCENE_HZ`, 1..10); modeld
  runs 10..14 times a second (fewer when it throttles), so the scene comes at 7..10 Hz;
* a road frame is published only once (same `seq` never twice) and only within 1 s of its arrival;
* `light`, `limit`, `signs`, `env`, `map` ride along only while their last message is younger than 2 s,
  3 s, 3 s, 5 s and 3 s (roadsense sends them about 3/s, at least 1/s, at least 1/s, 1/s and 2/s);
  otherwise the key is left out and the screen falls back to the health mirror (which has no rules);
* publishing runs only while the roadsense manager is `running` and the MFD manager is `on` or
  `grace` (without an MFD manager: roadsense alone decides); otherwise the socket is closed. When
  roadsense stops or stalls nothing is sent and the screen's own staleness applies (section 4).

Connection: 3 s connect timeout, reconnect after 1 s doubling to 10 s while active, a stream silent
for 5 s is reopened, pings are answered (roadsense pings every 20 s). The feed never starts, stops or
reconfigures roadsense and does not change its duty; it only reads what the stack already sends.

Config: `BACKEND_ROADSENSE_SCENE=1` (default on; needs `BACKEND_ROADSENSE_ENABLED=1`), `0` turns
the events off; `BACKEND_ROADSENSE_SCENE_HZ=10`. Host and port follow `BACKEND_ROADSENSE_API_HOST` /
`BACKEND_ROADSENSE_API_PORT`.

Budget, measured on the recorded roadsense messages of `tests/fixtures/roadsense_ws_2026-11-14`:

| Item | Value |
|---|---|
| roadsense `road` message received by the feed | about 15 kB, 10..14/s (about 180 kB/s on loopback) |
| work per road message that is not published | a 48-byte type peek, no JSON decode |
| decode + conversion per published scene (phone) | 0.31 ms on an i7-8850H, about 1 ms on the phone's cpu3: about 1 % of that core at 10 Hz |
| event on the wire (envelope, compact JSON) | about 0.65 kB with lanes, edges, path and lead; 0.85 kB with light, limit and env; 1.1 kB with four rules and two warnings on top |
| phone -> Pi link | about 11 kB/s (90 kbit/s) at 10 Hz |
| decode on the Pi Zero per event | envelope `json.loads` 0.011 ms + `SceneFeed.push` and `read_inputs` 0.046 ms on the desktop: about 4 ms on the Pi (x70), about 4 % of its core at 10 Hz, plus the scene redraws of section 10 |

The frontend client does not log `roadsense_scene` events (formatting one costs more than decoding
it on the Pi).

### 7.6 What is not known (lane L44, chris-integrator)

chris-integrator states per frame whether the camera is believable (`view.integrity.valid`, validity of the
vision source) and per product whether it is valid (`lead.valid`, `lanes.valid`, with a `reason`). The backend
(`SceneBuilder.build`) turns that into two scene keys and never shows a raw camera value in their place:

| Scene key | When | Effect in the scene |
|---|---|---|
| `vis: {"ok": false, "why"}` | the frame's `view.integrity.valid` is false, or a `lanes` message said `valid: false` within `invalid_hold_s` (5 s) | `lanes`, `edges` null, no `path`, `lead` null with `lead_unknown`; in `vw` no lines, no path, no lead, no road users |
| `vis: {"ok": true}` | the integrator says the camera is fine | nothing else changes |
| `vis` absent | an older roadsense (no `integrity`, no `valid`) | everything as before L44 |
| `lead_unknown: true` | `vis.ok` false, or the last `lead` message said `valid: false` within 5 s, or the `lead` topic (seen on this connection) aged out | `lead` null and no `lead_departed` cue (a lead that went invalid has no known departure); `lead_src` stays `"tracked"` |
| (lanes aged out) | the `lanes` topic was seen on this connection and is older than 0.5 s | `lanes`, `edges` null (never the raw lines); a malformed `lanes` message alone is ignored |

`lead.srcs` carries the integrator's `lead.sources[]` (the sensors behind the lead); nothing in this repository
string-matches `lead.source`. The fused copy `map.lead` carries `valid: false` when the integrator's lead is not
valid. The alert inputs (`alerts/inputs.py` `_scene_lead`) return `lead_unknown` instead of "no lead" and take no
fallback (fused copy, raw value) while `vis.ok` is false; the green-light helper does not count an unknown lead as
a clear road. The screen: section 4 (`CAMERA UNSURE`, `LEAD ?`).

Measured on the recordings of 2026-11-19 through chris-integrator (L43 at 424ef8e) and this backend
(`tools/mfd_chain_replay.py --glass`, docs/lanes/L44-chris-repoint.md): on the incident drive 151146 the camera is
held not believable from 206 s to the end (99.3 % of the driving), where the glass showed a phantom lead at about
5 m before; on the good drive 104128 `CAMERA UNSURE` shows in 6.1 % of the driving, 14 times in 38 min (the
integrator's false camera faults, L41 section 0, lengthened by the 5 s hold).

### 7.2 Map layer key `map` (`roadsense_scene.fused_to_scene`, `map_input_to_scene`)

roadsense's `fused` topic (roadsense docs/ARCHITECTURE.md "api-derived topic fused") combines its map
layer (`mapd`: position filter, map matching on an OpenStreetMap pack) with the camera, one fact at a
time with provenance. The scene carries a compact copy; the existing keys (`limit` = the camera-only
speed-limit engine, `env`, `signs`, ...) are unchanged. The screen draws `map.limit` (section 4) and the
elements of section 6.5.

```
"map": {"ok": true,                    # fused.map.available: the map layer is used (fresh, on a road, match >= 0.5)
        "state": "good",               # mapd position state: no_source | good | dead_reckoning | unknown
        "why": "no_position",          # only when ok is false: no_mapd | stale | no_pack | no_position | position_unknown | off_road | low_match_confidence
        "conf": 0.97,                  # match confidence
        "limit": {"kmh": 50, "src": "sign|sign_held|map|map_implicit|vision_default|unknown", "conf": 0.8,
                  "agree": "agree|conflict|vision_only|map_only|none", "rule": "built_up", "sign": "B-33", "var": true} | null,
        "road": {"cls": "primary", "name": "Ozimska", "ref": "DK46",
                 "oneway": true, "rbt": true, "link": true, "expr": true, "mroad": true, "dual": true, "bridge": true, "toll": true},
        "lanes": {"n": 2, "fwd": 1, "back": 1, "ego": 0, "onc_left": true, "src": "map:tagged+vision", "c": 0.8,
                  "p": [0.92, 0.08]},   # roadsense >= L20: probability per own lane from the left (only with its map count)
        "tunnel": {"in": false, "exit_m": 640, "entry_m": 840, "len_m": 2310, "src": "map|vision|map+vision|none"},
        "built_up": {"v": true, "src": "sign|map_tagged|map_class|map_landuse+env|map_landuse|env|none"},
        "ahead": {"pc": 0.62,
                  "junction": {"m": 412, "kind": "junction|roundabout|roundabout_exit|dead_end|no_way_on", "turn": -2, "minor": true, "c": 0.9},
                  "jn": [[412, 0.9, "j"], [655, 0.62, "r"]],
                  "curve": {"m": 300, "r": 150, "dir": "l|r"},
                  "limit": {"m": 655, "kmh": 90, "src": "maxspeed|implicit", "c": 0.81},
                  "feature": {"m": 230, "kind": "traffic_signals|crossing|stop|give_way|..."}},
        "pos": {"src": "gnss|dead_reckoning", "hacc": 2.1},
        "shape": {"ds": 40, "x": [0, 40, 79, 115], "y": [0, 1, 10, 27]},
        "lead": {"present": true, "d": 5.4, "y": 0.1, "v_rel": 0.0, "v": 0.0, "a": 0.0, "gap": 1.2, "ttc": 4.0,
                 "standing": true, "departed": true, "mode": "track", "id": 7},   # roadsense's tracked lead, when fused carries it
        "in": {"gnss": "headunit|synthetic", "fix": "3d|none|...", "fix_age": 0.4,
               "motion": "vehicle|vision|none", "tag": "prius-can|synthetic"},
        "syn": true}                   # only when set: mapd's position comes, or may still come, from a synthetic drive
```

| Field | roadsense source | Conversion |
|---|---|---|
| `ok`, `state`, `why`, `conf` | `fused.map.available`, `.state`, `.reason`, `.match_confidence` | `why` only when set |
| `limit` | `fused.speed_limit`: `limit_kmh`, `source`, `confidence`, `agreement`, `rule`, `sign`, `variable` | null without a limit; `var` only when true |
| `road` | `fused.road` (null without the map) | `cls` = `class`; flags only when true: `rbt` roundabout, `expr` expressway, `mroad` motorroad, `dual` dual carriageway |
| `lanes` | `fused.lanes` | `n` count, `fwd` / `back` own / oncoming direction, `ego` 0 = leftmost lane of the own direction (absent = unknown), `onc_left` the lane to the left is oncoming, `c` = `confidence` (lane tag quality x match confidence) |
| `tunnel` | `fused.tunnel` | `exit_m` = `exit_in_m` (in a tunnel), `entry_m`, `len_m` |
| `built_up` | `fused.built_up.value`, `.source` | |
| `ahead` | `fused.ahead` (null without the map) | `pc` = `path_confidence` (at the horizon); the nearest junction (`c` = its confidence), curve (`start_m`, `min_radius_m`, first letter of `direction`), speed-limit change (`src` = `source`, `c` = `confidence`: path up to it x the limit's own) and feature; m rounded. `jn`: up to 6 junctions within 700 m that have a side road which is not a service road, nearest first, as `[m, confidence, code]` with code `j` junction, `r` roundabout, `x` roundabout exit, `d` dead end, `n` no way on |
| `shape` | mapd `map.ahead.shape` (`s`, `x`, `y`; `map_shape_to_scene`) | the road along the most likely path beyond camera range: every second point (`ds` = 40 m of path) up to 600 m, x forward along the matched bearing, y right, whole metres. Only while `ok` and the `map` topic is fresh. `fused` does not carry the shape, so it is taken from the `map` topic the feed already reads |
| `jv` | mapd `map.ahead.junction_view` (`map_junction_to_scene`) | the junction view of section 6.6, only while `ok` and the `map` topic is fresh: `k` (`j` junction, `r` roundabout), `m` (metres), `c` (path confidence up to it), `ctl` (`s` signals, `g` give way, `t` stop; left out when unknown), `ln` (tagged lanes of the approach), `to` (number or name of the road the most likely path takes, 24 characters), `arms` = `[angle, flags, rank, exit_no]` (angle in degrees from straight on, right positive, 180 = behind; flags `x` can be driven into, `e` traffic comes out of it, `p` most likely path, `m` minor, `a` the approach arm of a roundabout; rank 0 main road .. 3 service; exit number in driving order or 0; at most 8), `ring` = `{r, n, p, on, car}` (radius m, exits, exit number of the path, on the ring, the car's angle on it). About 0.15-0.25 kB |
| `pos` | `fused.position.source`, `.hacc_m` | no coordinates are passed on |
| `lead` | `fused.lead` (roadsense lead tracker: `dist_m`, `lateral_m`, `v_rel_mps`, `v_lead_mps`, `a_lead_mps2`, `time_gap_s`, `ttc_s`, `standing`, `departed`, `mode`, `track_id`) | only when fused carries it; flags only when true. Not drawn. The same tracker's value at about 2/s: the alert functions read the top-level scene `lead` first when `lead_src` is `tracked` (section 7.1), this copy only without it, the raw `leads[0]` last |
| `in` | `map.input.gnss.source`, `.fix`, `.age_s`; `map.input.motion.source`, `.tag` | what mapd hears from the position feeders; `gnss: "synthetic"` marks a synthetic drive. Left out while the `map` topic is stale |
| `syn` | the backend's `SyntheticTaint` over every `map` message | true from the first message whose `input.gnss.source` is `synthetic` until mapd reports `no_source` / `unknown` or `good` with a non-synthetic fix as the newest; covers the residue after a synthetic drive, when mapd still dead-reckons from the synthetic place while `in.gnss` already says `headunit` (an older mapd has no position reset; a newer one gets the feeder's `reset` when a session ends, [POSITION_FEEDER.md](POSITION_FEEDER.md) 5.1). Kept across WebSocket reconnects, lost on a backend restart |

Without a position source (no fix, no feeder, mapd absent) `ok` is false and every fact is roadsense's
vision value (e.g. `limit.src` `sign` / `vision_default`, `tunnel.src` `vision`): the screen can keep
using `limit` and treat `map` as absent. The position input itself is [POSITION_FEEDER.md](POSITION_FEEDER.md).
Size (compact JSON): about 0.65 kB with the map available (test example `FUSED_MAP`, without `in` and `shape`; `in` adds about 0.1 kB, a full `shape` up to 0.17 kB), 0.23 kB without.

### 7.3 Road geometry key `geo` (`roadsense_scene.roadgeom_to_scene`)

The geometry of roadsense's `view.road` (api 2; until then the topic `roadgeom`) is cut down to what the
screen draws and rides on the scene event of the same `view` message while the map layer is in use
(`map.ok`), roadsense trusts the position (`view.road.position.trusted`) and uses the map part
(`view.road.map.used`), and the position is not synthetic. Metres, x ahead of the camera, **y right** (the
frontend flips it), one decimal. `"ap": true` is added when roadsense marks the position approximate (dead
reckoning, a weak or held position): side roads and the ring are then drawn at 60 % brightness.

```
"geo": {"v": 60.0,                  # the camera's lanes are drawn up to here
        "w": 3.4,                   # lane width
        "p": [[60.0, 0.1, 9], [120.0, 0.3, 9], [200.0, 6.0, 5]],   # the ego lane's centre from v on: x, y, confidence 0..9 (tenths)
        "s": 200.0,                 # the path steers the picture up to this x (section 6.7)
        "end": "h",                 # why p ends: h horizon (400 m), p path end, d dead end, n no way on, i the turn signal's junction
        "br": [["xe", 1, 6.0, [80.0, 1.7, 80.0, 7.7, 80.2, 45.0]]],   # side roads: flags, rank, width m, points x,y,...
        "ring": [44.0, -1.7, 14.0, 4.5, 0],     # roundabout: centre x, y, radius, road width, 1 = the car is on it
        "way": "i"}                 # only when the way on was chosen by the turn signal
```
`p` is thinned (0.25 m tolerance within 120 m, 1 m beyond, at most 28 points; the points where the
confidence steps are kept). `br` flags: `x` can be driven into, `e` traffic comes out of it, `m` service
road, `r` an arm of the ring, `w` the way on by the turn signal; rank 0 main road .. 3 service; at most 8,
nearest first, service roads only within 70 m. Size on the synthetic drive: 190 bytes in the median, 530
at the 95th percentile (at a roundabout), 580 at most: the event grows from about 1.1 kB to 1.3-1.7 kB.
Conversion in the backend: 0.06 ms per message on the laptop.

Driver intent. `CanMotionTap.set_turn_signal("left" | "right" | "both" | "off")` (position feeder) puts
`turn_signal` into the motion messages for mapd, which relays it; roadsense then selects the side road or
exit on that side (`geo.br[].w`, `geo.way`). Nothing calls it yet: the turn-signal lamps are on BEAN and not
decoded. The place that decodes them calls it once a second or on change; no other code has to change.

### 7.4 Display channel key `vw` (roadsense 2.0 topic `view`, lane L19, 2026-11-18)

roadsense separates what it measured (`road`, `lanes`, `lead`, `lights`, ...: no display latency, held values
marked) from a display channel `view` for consumers that draw (roadsense docs/ARCHITECTURE.md, "api-derived topic
view"). The backend subscribes to `view` too; while it is fresh (0.5 s):

* the scene is built **per `view` message**, the last message roadsense sends for a frame (road, lead, lanes,
  view). Built per `road` message, the scene carried the lead and lanes of the previous frame in
  4.5 % of the scenes on the 2026-11-17 drive; now 0.03 %. The 15 kB `road` message is no longer decoded;
* the top-level keys stay the measurement (`lead` from the tracker, `lanes` / `edges` from `lanes`, `light` from
  `lights.ego`): the alert functions read those;
* a block `vw` carries what the screen draws:

```
"vw": {"t": 149350123,                        # frame time of the view message, ms (roadsense's monotonic clock)
       "lanes": [L, L, L, L], "edges": [L, L],  # L = {"y": [...] at the scene x, "prob": 0.3..1, "f": fade 0..1 (only < 1)} or null
       "path": {"y": [...]},
       "lead": {"id": "lead:12", "d": 34.2, "y": 0.3, "v": -1.2, "f": 0.6} | null,   # v: relative speed, m/s
       "light": {"id": "light:7", "state": "red", "d": 41.0, "y": 2.5,               # car frame, y right
                 "vx": -12.0, "vy": 0.0, "f": 1.0, "flashing": true, "q": true, "held": true,
                 "alt": {"s": "green", "side": "l"}} | null,
       "objs": [{"id": "ru:4", "k": "human", "d": 18.0, "y": 4.0, "vx": -8.0, "vy": 0.0, "f": 0.5,  # lane L42, nearest first, <= 10
                 "s": "p", "m": "s", "w": 1, "ttc": 2.4, "sd": 1.6, "c": 1}],   # radar marks / radar view: only when known
       "alert": {"lvl": "t", "d": 30.0, "y": 0.1, "ttc": 2.1, "lead": true},   # the radar's obstacle / threat, or absent
       "rdr": 1,                                                               # the radar spoke for this frame, or absent
       "rd": [{"id": "ru:9", "k": "car", "d": -14.2, "y": 3.3, "vx": -14.0,     # radar view, ALL ROUND (2026-11-23), <= 16
               "s": "p", "sd": 3.5, "st": "r", "ago": 6.1}]}                    # st: c coasting, r remembered; "L": 1 lead
```

Radar view keys (lane radar-view, 2026-11-23; short keys, each only when known, so a camera-only road user costs
nothing extra):

| Key | chris-integrator `view` source | Conversion |
|---|---|---|
| `objs[].s` | `attrs.threat` / `attrs.obstacle` / `attrs.parked` (lane radar marks, 76f2c43) | `t` / `o` / `p`, in that order |
| `objs[].m` | `attrs.motion` | `s` stationary, `m` moving; `unknown` and absent: no key |
| `objs[].w` | `attrs.with_traffic` | `1` when true |
| `objs[].ttc` | `attrs.ttc_s` | 0.1 s, when a number >= 0 |
| `objs[].sd` | `sx` (1 sigma of the drawn position along x) | 0.1 m, from 0.5 m |
| `objs[].c` | `attrs.source` not `radar` (e.g. `roadusers`: the camera's detector) | `1`: placed by the camera alone (no radar verdicts; the screen draws the camera's range error) |
| `lead.ttc`, `lead.sd` | the lead object's `attrs.ttc_s`, `attrs.dist_std_m` (else `sx`) | as above |
| `rdr` | the view message carries the key `alert` (null or not): the integrator adds it only while its radar is fresh (`plugins/trackers.py`) | `1`, else absent |
| `rd` | `around` (chris-integrator lane radar-view-360: every object within 85 m all round, remembered ones and the lead included; its docs/TOPICS.md) | one entry per object: `id`, `d`, `y` (right), `vx` = `gx` - `ego.speed_mps` (relative, like `objs`), `vy` (absent when 0), `k`, `s` from `fl` (`t` / `o` / `p`; never `t` / `o` for a remembered one), `m` (absent for a parked one: standing), `w`, `L`: 1 the lead, `ttc` with `t` / `o`, `sd` from 0.5 m, `st` `c` coasting / `r` remembered with `ago`, `f` fade. At most 16 (`AROUND_MAX`): threats, obstacles and the lead first, then the nearest all round; sent nearest first. Absent when the integrator sends no `around` (the radar view then draws `objs` and `lead`) |

The cap is 10 road users (was 8; the integrator sends at most 12). With more, what stands in the way (`t`, `o`) is
kept first, then the other non-parked ones, then the parked ones, each nearest first; the list goes out nearest
first. Size: about 75-90 bytes per road user, so ten add about 0.2 kB to an event at most (about 2 kB/s on the
phone -> Pi link at 10 Hz); a scene without radar data is unchanged. `rd` adds about 80 bytes per object in compact
JSON (95 with the default separators): 1.25-1.55 kB with 16 objects (the demo's city street and parked rows), about
12-15 kB/s at 10 Hz, on top of a `vw` of about 1.45 kB in those scenes. The car's own speed is not sent: the screen
has `vehicle.real_speed_kmh` (`SceneInputs.real_speed_kmh`).

Road users by class (roadsense lane L42, 2026-11-19): `vw.lead.k` is roadsense's voted class of the lead
(`human`, `bike`, `motorbike`, `car`, `van`, `truck`, `bus`, `tram`) and `vw.objs` the other road users roadsense
could place (view objects of kind `road_user`, camera only, positions approximate: about 15 % of the distance at
20 m, 30 % at 40 m). The backend sends `k` only while the class's confidence reaches 0.5 (0.35 for a person,
bike or motorbike: those the detector tells from vehicles reliably); without `k` the screen draws the generic
vehicle (the car shape, as before). The screen (`inputs.road_user_kind`, `render.draw_road_user`) draws the lead
and the objects by kind: car, van (taller, door split), truck (tall box, door split), bus (tall, wide rear
window; a tram is drawn as a bus), motorbike (fat tyre, tail lamp, rider), bicycle (thin wheel, rider) and person
(stick figure), persons and two-wheelers in the warning colour; 1 px lines and flat fills (1-bit). Objects come
and go with the view's fade (`f`), are carried by their velocity between samples like the lead, and the class
cannot hop from frame to frame: it is a vote over the object's life in roadsense, and a change of `k` on the
same id needs twice the evidence of the shown class there.

The screen (`inputs.parse_scene`, `director._update_road_view`, `director._update_light`):

* draws lanes, edges, path, the lead and the ego light from `vw`; a fading line is dimmed by its `f`;
* places each sample on its own clock by `t`: the offset between the two clocks is the smallest (arrival -
  frame time) over the last 3 s (the link only adds delay), so the WebSocket, the 10 Hz publish cap, the ZMQ
  poll (50 ms) and the link's jitter do not move the picture; the lead and the light are carried by their
  velocity from the sample's frame time to the frame being drawn (at most 0.35 s) and only the corrections are
  eased (0.08 s); lines move with their own rate (L22): each point's lateral rate is taken from the last two
  samples and their frame times, the line is drawn 0.1 s behind "now" on roadsense's clock, and only the
  correction at a new sample is eased. The samples reach the screen unevenly (13 frames a second at the source,
  at most 10 passed on: frame times 75 or 150-225 ms apart), and easing towards the newest sample made a stair
  of a line that sweeps in a turn: drawn steps over 0.3 m at 30 m on the 2026-11-17 day drive 15 (0.3 s
  low-pass, before L19) -> 56 (0.1 s ease, L19) -> 6 (L22). A line that is still fading in is placed, not
  moved; a line whose length changes keeps the motion of the part that stays;
* the light is drawn where `vw.light` puts it in the car frame (before: `lights.ego.lateral_m`, the offset from
  the planned path, placed as if from the camera axis);
* while the car stands in traffic (road view open) the road picture is redrawn whenever what it shows moved by
  about a pixel (`director.road_sig`, at most `fps_scene`); before L19 the road was redrawn only while moving,
  so the lead, lanes and light froze until the car started (on the 2026-11-17 drive: up to 227 s without a
  redraw behind a standing car).

Without `view` (an older roadsense) everything is as before (sections 7.1-7.3). Measured with
`tools/scene_feed_replay.py` on the recorded drives (docs: roadsense docs/lanes/L19-view-channel.md).

### 7.5 roadsense api 2: the whole road scene from `view` (lane L22, 2026-11-18)

Since roadsense 2.0 the display channel carries the road as one picture, `view.road` (roadsense
docs/ARCHITECTURE.md, "view.road: the road as one picture"), and the screen draws its whole road scene from
that one message of one frame. The alert functions keep reading the measurement keys (`lead`, `lanes`,
`light`, `limit`, `signs`, the facts of `map`).

| drawn element | scene key | until L22 from | now from |
|---|---|---|---|
| lanes, edges, path, lead, ego light | `vw` | `view` (L19) | `view` (lines, objects) |
| road beyond the camera, side roads, ring | `geo` | topic `roadgeom` | `view.road` (`centre`, `branches`, `ring`, `way`) |
| junction / roundabout schematic | `map.jv` | topic `map` (`ahead.junction_view`) | `view.road.junction` (the same object, its distance carried to the frame, `approximate` -> `"ap": true`) |
| lane boxes | `map.lanes` | topic `fused` (`lanes`) | `view.road.lanes`: `n`, `fwd`, `back`, `ego` (the lane roadsense lights, with its own hysteresis), `lk` (the likely lane when none is lit), `p`, `c`, `onc_left`, and only while a navigation route is followed (never today, L36) near a junction with painted arrows `tl` / `tp` |
| far road beyond 100 m when `geo` is absent | `map.shape` | topic `map` | unchanged (the only map element still drawn straight from a measurement topic; it has its own camera-agreement gate, section 6.5). To decide: drop it, now that `geo` covers the case |

`map.lanes` near a junction with painted turn arrows (map pack format 2, OpenStreetMap `turn:lanes`), sent
only while a navigation route is followed (below):

```
"lanes": {"n": 4, "fwd": 3, "back": 1, "ego": 1, "c": 0.9, "p": [0.05, 0.9, 0.05],
          "tl": ["l", "t", "tr"],     # per own lane, from the left: l left, t straight on, r right, u turn back, m merge; "" = no arrow
          "tp": [0, 1, 1]}            # the lanes that lead where the most likely path goes
```
The arrows ride along from 120 m before their stretch (`TURN_ARROWS_AHEAD_M`) and only while they count the
same lanes as the boxes. `maplayer.lane_boxes` draws them inside the 9 x 14 px boxes (7 x 11 px each: a stem
with a head for straight on, a branch for a turn, a hooked arrow for a lane that only turns): black on the lit
lane, in the ego-lane colour on the lanes of the most likely way, dim on the others. They show what is painted
on the road; like the schematic's bright arm, the "likely way" is the map's guess, not a route.

![Turn arrows in the lane boxes](images/mfd_l22_turn_arrows.png) ![Turn arrows, own lane unknown, junction approximate](images/mfd_l22_turn_arrows_likely_approx.png)

**Turn arrows only with navigation (L36, owner's ruling 2026-11-19: "remove the boxes with direction with no
nav active; lanes arrows flicking pls fix").** The arrows were drawn from 120 m before every junction with
tagged turn lanes, with no route, and the "lanes of the way" were the map's own guess. They are now behind one
condition, `roadsense_scene.route_active(view.road)`: true only when roadsense's `view.road.route` is
`{"active": true, ...}`. No route source exists in the system today (the car has no navigation feed;
roadsense >= L36 sends `route: null`, older roadsense no `route` key; the turn signal, `way.source:
"intent"`, is not a route), so `tl` / `tp` are never sent and the boxes are drawn plain. A future route feed
switches them on without a change here; the drawing code (`maplayer.lane_boxes`) is unchanged.

The plain lane boxes (count, own lane lit, likely lane outlined, oncoming boxes) stay: they are the lane
layout element of section 6.5 (drawn since L20, with or without a junction ahead), not the arrows the owner
asked to remove. Overrule: `map_lanes` false hides them as well.

Against flicker (measured on the drives of 2026-11-19 with `tools/mfd_chain_replay.py`, section 11.0):
roadsense L36
fixed the source (the arrows vanished on every frame older than its map message; a held, monotone stretch;
arrows only for as many lanes as the boxes count; a new lane count after 2 s). The `MapDirector` adds a second
line: the boxes stay through a drop-out of up to 1 s (`LANES_HOLD_S`; roadsense's trust, a scene without
them), and arrows (when a route sends them) appear after 0.3 s unchanged (`TURN_ON_S`), stay through a
drop-out of 1 s (`TURN_HOLD_S`) and are never kept for another number of lanes. No single scene switches
either on or off.

| on the glass, per minute (before -> after) | 20261119-104128 | 20261119-113201 | 20261119-151146 |
|---|---|---|---|
| turn arrows on/off, car code before, roadsense before | 4.93 | 0.54 | 13.96 |
| turn arrows on/off, car code before, roadsense L36 | 0.21 | 0.27 | 0.61 |
| turn arrows on/off, car code L36 (no route) | 0 | 0 | 0 |
| lane boxes (2+ lanes) on/off | 0.31 -> 0.31 | 0.54 -> 0.40 | 1.13 -> 1.04 |
| of which shorter than 3 s | 1 -> 1 | 4 -> 1 | 3 -> 2 |
| box count changes | 0.18 -> 0.18 | 0 -> 0 | 0.22 -> 0.22 |

The remaining box on/off follow roadsense's map trust (a match lost for seconds), not a single frame. 151146
is the drive with the camera knocked about 8 degrees off its calibration. Reproduce (system python3 with
numpy; `--car` replays another checkout's car code, `--roadsense` another roadsense):

```
python3 tools/mfd_chain_replay.py REC/20261119-151146 --roadsense ~/projects/roadsense --car OLD_CHECKOUT   # before
python3 tools/mfd_chain_replay.py REC/20261119-151146 --roadsense ROADSENSE_L36                           # after
```

![Junction approach, no route: plain boxes](images/mfd_l36_junction_no_route.png) ![The same with a route active](images/mfd_l36_junction_route.png)

What roadsense now decides and the screen no longer has to: whether the map layer may be drawn at all
(`view.road.position.trusted`: match confidence over about 2 s with hysteresis 0.55 / 0.40, a 2.5 s hold over
a drop-out), whether a junction is near enough for the position error, and when it is only approximate. The
`MapDirector` gates of sections 6.5-6.7 stay as a second line (they also need the fused map layer, `map.ok`);
`junction_approx` is set when either side says so. With a roadsense older than 2.0 (no `view`) the screen
shows the camera's road, the fused facts and the lane boxes from `fused`, but no junction schematic and no
`geo`: the car computer of this branch needs roadsense 2.0 for those.

### 7.7 Drive of 2026-11-26/27: which way a vehicle faces, where it stands, no navigation boxes

**Which way a vehicle faces.** The road view had one picture of a vehicle: from behind, with red tail lamps. An
oncoming car and a car crossing from the left were drawn like that. chris-integrator's `view` now carries the
heading of every road user it draws from its radar (`hdg`, with `hdg_src`: `motion` once the object was seen
driving, `guess` before); the backend passes it as `vw.objs[].h` (whole degrees, 0 = the car's own direction,
positive to the right, +-180 = towards the car), `hm: 1` (known from its motion) and `ln` (length, m).
`inputs.vehicle_face` turns it into what the vehicle shows the car, and `render.draw_road_user` draws that:

| heading (from the car's direction) | drawn | lamps |
|---|---|---|
| within 50 degrees | its rear (`draw_vehicle_rear`) | red tail lamps |
| beyond 130 degrees | its front (the same body, `face="front"`) | white head lamps low on the body, a glow, nothing red |
| between | its side (`draw_vehicle_side`: as long as `ln`, within the kind's range), nose to the left or right | white at the nose, red at the tail |
| not sent (an older integrator, a camera-only object) | the body | none |
| any, with the front end only a guess (`hm` absent) | the body in that shape | none |

No lamps on a guess: on the recordings a standing vehicle's guessed front is wrong for about half of those that
face the car (the pose head calls a car with its head lamps on "rear" often enough). A vehicle that was seen
driving keeps its lamps when it stops. The lead keeps its own picture (the `lead` topic: from behind, stop
lamps). People, bicycles and motorbikes are drawn as before.

**Where it stands.** The view's `x`, `y` of a road user were the radar's near point: for a vehicle in the next
lane its corner towards the car's own lane, and the screen drew the vehicle's whole width centred on it: half a
metre and more into the car's lane (chris-integrator docs/TOPICS.md has the numbers). The view now gives the
middle of the body; nothing changed here for it (the screen's scale is right: 1.8 m is 22 px at 10 m and 14 px
at 40 m where a 3.5 m lane is 44 and 27 px; the least width of 7 px is never reached within 70 m).

**No navigation boxes without navigation** (owner 2026-11-27: "direction (nav-like) boxes started to show up
again; they were supposed to be disabled completely until navigation is implemented"). L36 (2026-11-19) had
removed the turn arrows from the lane boxes and kept the junction schematic and the map's lane boxes. Both need
a map position; the drives between had none (`map.state: no_source` on 2026-11-22 and 2026-11-26), the evening
drives of 2026-11-27 had one again, and both came back: the schematic for 40 s and 38 s, the boxes for 127 s
and 84 s of the two drives (281 s and 542 s; `SceneBuilder` and the director on the recorded messages). Now
one condition gates all of it, on both sides:

* backend: `route_active(view.road)` (true only for `view.road.route = {"active": true}`; no route source
  exists) decides `map.jv` (not sent without a route), `map.lanes.tl` / `tp` (as since L36) and the mark
  `map.nav: true`;
* screen: `mapinfo.NAV_ONLY = ("junction", "lane_boxes")`: `MapDirector.junction` stays None and
  `maplayer.lane_boxes` / `maplayer.junction` draw nothing unless the scene says `map.nav` is true. No tuning
  switches them on without it (`map_junction`, `map_lanes` only switch them off with a route).

`map.lanes` still travels as data (the tint of an oncoming neighbour lane reads it). The camera's own lane
boxes (drawn when a neighbouring lane is SEEN, on every drive, also without a map) are not navigation and stay;
`lane_indicator: false` in `mfd_scene_tuning.json` removes them too. The road picture's continuation on the
map (section 6.7: the lane beyond the camera's reach, side roads, a roundabout as a ring) is not a box and
stays as well (`road_geo`). On the same recordings with this code: schematic 0 s, map lane boxes 0 s.
Tests: `test_no_navigation_no_direction_boxes`, `test_the_backend_and_the_screen_share_one_navigation_gate`
(tests/test_mfd_scene.py), `test_nothing_that_looks_like_navigation_without_a_navigation_route`
(tests/test_roadsense_scene.py). The demo's map shots show the schematic and the boxes as with a route.

## 8. Requests

### 8.1 Backend (this repository)

The event `roadsense_scene` (section 7.1) and the health mirror (`RoadsenseState.health`:
`speed_limit`, `lights`, `env`) cover everything the screen draws today. Open on the car side:

| Item | Type | Meaning |
|---|---|---|
| cruise state | `vehicle.cruise_active`, `.cruise_main_switch`, `.cruise_set_speed`, `.cruise_memory_speed`, `.cruise_drive_request` | decoded and verified 2026-11-16 (BEAN_SIGNALS §1); `cruise_drive_request` (21D3 C, raw 0..~110) is not drawn |
| cruise gap | `vehicle.cruise_gap: Optional[int]` 1..3 | read if present; the car has plain cruise, so this waits for a longitudinal controller |
| high beam | `dynamics.high_beam` / BEAN `lamp_high_beam` | the bit was never seen set on this car; the high-beam fan is drawn when it is |

### 8.2 roadsense

| Request | Field, meaning, units, rate |
|---|---|
| Scene topic | api-derived topic `scene` on `/ws` with exactly the mapping of section 7, 10 Hz: down-sampled lane/edge polylines (11 distances instead of 33), `leads[0]`, the ego light, the limit. Removes the resampling from every consumer and the 15 kB `road` message per model run from the loopback socket (the backend needs 0.6 kB of it) |
| Road edge confidence | `road_edges[i].prob` (or the `y_std` already sent, summarised) 0..1, per model run, so a doubtful edge can be dimmed or left out like a lane line |
| Light distance from the road | `lights.ego` `lateral_m` measured from the camera axis, or the path offset at that distance alongside it, m, 3/s (today it is the offset from the planned path) |
| Other vehicles | `objects[]` entries `{"track_id", "kind", "x" m, "y" m, "v_rel" m/s, "prob"}` for vehicles in adjacent lanes and oncoming, 5..10 Hz. Partly there since roadsense lane L42: `view.objects` of kind `road_user` (camera only, placed where the detector sees the ground contact: from about 19 m outwards with the light views, nearer with the optional road-user view), `vw.objs` here |
| Lead vehicle class and stop lamps | class: done (roadsense L42, `vw.lead.k`, a vote over the track's life; `van` never comes from the present detector, which has no van class); `lead.braking` bool still wanted, 5 Hz |
| Lane line type | per lane line `"type": "solid|dashed|double"`, 2 Hz, so dashes can be drawn and scroll (a double or solid centre line also tells that the lane beyond it is oncoming) |
| Lane layout | `lanes: {"count": n, "ego_index": i, "oncoming_left": bool}` (or a per-lane `direction: same|oncoming|unknown`), 1..2 Hz: how many lanes the carriageway has, which one the car is in, and whether the left neighbour is oncoming. Today only four lines with probabilities exist |
| Street lamps and roadside furniture | `objects[]` with `kind: "lamp"`, `x`, `y`, `state: "on|off"`, 2..5 Hz (the renderer draws them already; the demo feeds simulated ones). The roadside of section 6.2 is label-driven decoration until then |
| Stop line | `light.stop_line_m` / a `stop` rule distance in m, 5 Hz |
| Rules in the health summary as data | `/v1/health` `rules` as `[{"id", "sign", "value", "side"}]` instead of display strings, so a consumer without the WebSocket can show the signs (today: `"B-36 no stopping (R)"`) |
| Sign values | `value` for `height_limit`, `weight_limit`, `width_limit` (the rule table says "value unreadable"): number + unit, on change |
| Rule distance | `in_effect[].remaining_m` is sent by roadsense already; a `rules.ahead[].range_m` confidence would let the screen fade a warning that is probably passed |
| Wet road / wipers | `env.road: "dry|wet|snow"` 0.2 Hz, to tint the road surface (weather says what falls, not what lies) |
| Enclosed-place exit | `env.exit_in_m` for `tunnel` (portal light ahead), m, 1 Hz, so the tunnel can show its end |
| Vulnerable road users | partly there (roadsense L42): persons, cyclists and motorbikes in `vw.objs` (`k` `human` / `bike` / `motorbike`) where they can be placed; near ones need the optional road-user view |

### 8.3 Map layer: the earlier proposals and what became of them

Proposals of the lane before (mock-ups `mapui_mfd_proposal_*.png`, filedrop gallery `set=mapui`). Built
2026-11-15, in a different form: tunnel exit, lane layout, limit change ahead (section 6.5). Not built:
curve and junction pictograms (warnings, the alerts lane).

Open towards roadsense (nothing blocks the screen):

| Item | Meaning |
|---|---|
| match confidence at side roads | `match.confidence` falls under 0.5 for one or two messages at many side roads although the matched road does not change (recorded synthetic drives, GNSS sigma 3 m: Opole 435 village street every 2..20 s, Krakow and Warsaw centre most of the time). `fused` then reports the map unavailable and the limit sign switches to the vision value for that moment. The screen's map elements bridge it (2.5 s hold, 3 s average); the limit sign of section 4 does not. A hysteresis in roadsense's fusion would fix it at the source |
| `fused.ahead.shape` | `fused` leaves the shape out; the backend takes it from the `map` topic |
| lane-level ego index | `ego_index` is known for one or two lanes per direction or the rightmost lane only; on three lanes in the middle it is null and the boxes are not drawn |

| Use | Field | Where on the screen (as proposed) |
|---|---|---|
| curve ahead | `map.ahead.curve` (`m`, `r`, `dir`) | the warnings slot of the top line: the curve pictogram with `R150 300` in amber, a quiet 8 px `MAP` tag under it; only for radii under ~200 m within `warning_max_m`; a camera warning sign wins |
| junction / roundabout ahead | `map.ahead.junction` (`m`, `kind`, `turn`, `minor`) | same slot, roundabout pictogram for `roundabout`; minor junctions never |
| tunnel exit | `map.tunnel.in`, `.exit_m` | bottom-left corner (the perception status place, empty when live): `TUNNEL EXIT` caption + distance in Terminus 14; answers 8.2 "enclosed-place exit" from the map |
| lane layout | `map.lanes` (`n`, `fwd`, `back`, `ego`, `onc_left`) | the lane boxes bottom-right, also when the camera sees no neighbouring lane: own-direction boxes as today, oncoming boxes dimmer, ego lit; answers 8.2 "lane layout" from the map |
| limit change ahead | `map.ahead.limit` (`m`, `kmh`) | a small limit ring with the distance left of the limit sign, within 300 m |

## 9. Future data / sensors

Wanted by the design, not available from the car or roadsense today, and therefore not drawn:

| Element | Needs |
|---|---|
| traffic in adjacent lanes, oncoming traffic | roadsense object tracks (8.2) |
| lead vehicle type; its real stop lamps (today: the model's deceleration estimate) | roadsense (8.2) |
| dashed / solid lane lines | roadsense lane line type |
| street lamps, bollards, barriers as detected objects | a detector in roadsense (drawing code exists: `objects` kind `lamp`) |
| stop line at a red light or stop sign | roadsense |
| pedestrians, cyclists, cones | roadsense object classes (drawing code exists) |
| values on height / weight / width limit signs | roadsense sign reading |
| end of a tunnel ahead, wet road | roadsense env (8.2) |
| rear-left / rear-right / back door separately, bonnet | body switches the BEAN frame does not separate; a satellite input or a further BEAN decode |
| turn signals, hazard lamps, reversing lamp, rear fog | turn signals and hazards are on neither CAN nor BEAN (checked 2026-11-17, [BEAN_SIGNALS.md](BEAN_SIGNALS.md) §6): `vehicle.turn_signal` needs a lamp source; reversing lamp, rear fog not decoded yet |
| adaptive-cruise gap and target | the car has plain cruise (the gap bars are reserved in the slot) |
| blind-spot markers | side radar or a rear/side camera |
| traffic behind | a rear camera in roadsense |
| parking distance arcs in the parked view | ultrasonic sensors |
| steered front wheels in the parked view | a layer fed by `dynamics.steering_angle` (steering wheel degrees, + = left, CAN 0x025 × 1.5°); road-wheel angle = that / steering ratio (19.1 nominal, 21–29 effective, [POSITION_FEEDER.md](POSITION_FEEDER.md) §3) |
| speed-limit source by map | done through roadsense's map layer (section 4); needs a real GNSS source on the car (the head unit, [POSITION_FEEDER.md](POSITION_FEEDER.md) 4) |

New elements go in as a layer function in `scene/render.py` (the layer list is in its docstring) fed
by a field of `SceneInputs`; world objects only need a `kind` branch in `_draw_object`, a new sign a
function in `signs.py`, a new place a `_place_<label>` method in `scenery.py`.

## 10. Performance budget

### 10.1 Frame pacing

The UI loop (`core/app.py`) renders a frame only when the picture can have changed
(`ui/scene/pacing.py`, rates in section 12):

| Situation | Loop passes/s | Frames/s |
|---|---|---|
| nothing changes (parked, nobody touches) | `fps_loop` (10) | store snapshot (1 Hz from the backend) + power-history step (1 Hz) + `fps_idle` refresh: 1..2 |
| scene animates (driving, camera swing, doors; `MainScreen.moving()` = the director's `animating`) | `fps_scene` (20) | the scene's redraws, at most `fps_scene` |
| a panel pulses (focus shown, edit mode) | `fps_touch` (20) | `fps_pulse` (5) |
| touch / MFD button / drag, for `touch_hold_s` after it | `fps_touch` | `fps_touch` |

What each frame costs is kept small by caching:

* `MainScreen` keeps the chrome (side panels, borders: everything drawn before the centre page) as
  a surface. It is re-drawn on a store snapshot, input, page switch, while a panel animates and at
  least every `1 / fps_idle` s; otherwise the frame is the cached chrome plus the centre column.
* While the app draws no overlay (touch feedback, FPS counter), a frame that reuses the chrome
  re-draws and pushes only the centre column (x 120..359, `present_rect`).
* A frame is stamped with the time the pacer decided it, not the end of its render: stamped late,
  a 20 ms render pushed every other 20 Hz pass under the `SLACK * 1 / fps_touch` limit (11 of 20
  frames/s measured).
* A road event alone (no new store snapshot) re-reads only the perception fields
  (`inputs.read_perception`, 2.0 ms on the Pi instead of 2.8 ms for `read_inputs`); lane / edge /
  path lists take a one-comprehension fast path when all values are floats.
* The framebuffer is mapped as a pygame surface (`pygame.image.frombuffer(mmap, size, "BGRA")`), so
  a push is one SDL blit into it (alpha forced opaque; byte-identical to the old
  `convert_alpha` + `tobytes` + write path, which stays for padded rows or equalizer gains).

Measured on the Pi Zero (production loop, `Application` with a fake twin: state at 1 Hz,
`roadsense_scene` at 10 Hz, real `/dev/fb0`, production service stopped):

| Case | CPU | Frames/s | ms per frame (compose + push) | push |
|---|---|---|---|---|
| before pacing, parked | 95 % | 28 | 34 | 17 |
| before pacing, driving | 95 % | 23 | 38 | 17 |
| parked | 9 % | 1.9 | 20 (mostly chrome re-draws after a snapshot) | 3.6 |
| driving, 10 Hz scene events | 26 % | 8.8 (scene redraws as before) | 20 | 2.4 |
| driving, 5 Hz scene events | 24 % | 8.9 | 20 | 2.3 |

Pieces on the Pi: chrome re-draw 18 ms, frame with cached chrome 4 ms + scene redraw 4.4 ms,
`read_inputs` per scene event 2.9 ms, a full-surface fill or blit 1.1..1.3 ms.

#### 20 fps driving scene (2026-11-15)

Why 20 frames/s are 20 different pictures although road events come at most 10 times a second:
the director moves the lanes, road edges, planned path and lead vehicle towards the newest event
on every UI frame (exponential low-pass, `SMOOTH_TAU_S` 0.3 s, frame-rate independent), and the
floor scrolls with the distance travelled. On the demo drive timeline at 20 loop passes/s with
events at 10 Hz every scene redraw differs from the previous one and half of them fall between two
events (`tests/test_mfd_pacing.py::test_scene_frames_between_events_are_new`). World objects
(`objects`) jump per event; the backend feed sends none today. Sign / limit / light changes are
discrete anyway.

Event rate: roadsense's modeld ran 13.7..13.9 road messages/s on the phone (GPU backend,
`--max-hz 20`, journal 2026-11-13 22:06); the backend publishes at most `BACKEND_ROADSENSE_SCENE_HZ`
(10). Raising it to 15 (all model frames) cost 0.4 % CPU on the Pi but made frame intervals less
regular (p90 86 ms instead of 72 ms); behind the 0.3 s low-pass the extra samples change the
picture little, so 10 stays.

Measured on the Pi Zero (`tools/mfd_bench.py`, same method as above, 30 s after 6 s warm-up):

| Case | CPU | Loop passes/s | Frames/s | frame interval p50 / p90 / p99 |
|---|---|---|---|---|
| parked, before (`fps_scene` 10) | 9.4 % | 10.0 | 1.9 | |
| parked, now | 9.2 % | 10.0 | 2.0 | |
| driving, before (`fps_scene` 10), 10 Hz events | 26.3 % | 10.0 | 8.9 | 101 / 179 / 191 ms |
| driving, `fps_scene` 20 before the decision-time stamp | 31.3 % | 19.7 | 11.0 | |
| driving, now (`fps_scene` 20), 10 Hz events | 41.1 % | 19.5 | 18.2 | 54 / 72 / 105 ms |
| driving, now, 15 Hz events | 41.5 % | 19.0 | 17.7 | 55 / 86 / 132 ms |

Where the driving CPU goes at 20 fps (per second): scene redraw 12.7 ms x 17.9 = 23 % (the demo
drive timeline with lead, objects, signs and roadside; 4.4 ms for the single snapshot above),
centre-column frame with cached chrome, strip and push about 7 ms x 17.9 = 12 %, chrome re-draw
17 ms x 1 = 1.7 %, `ScenePage.update` 3 ms x 19 = 5.7 %. Frames lost (18 of 20) are passes that
overran 50 ms: the 1 Hz snapshot pass (chrome re-draw + scene) and event parsing on top of a frame.
Budget: total `mfd` CPU while driving stays under about 60..65 % (single core: the link reader and
touch handling need the rest).

### 10.2 Desktop numbers

Measured on a desktop (i7-8850H, pygame-ce 2.5.8, `SDL_VIDEODRIVER=dummy`), whole
`MainScreen.update + render` per frame; the Pi estimate uses x70 (the Pi ran the first version of the
screen, 0.56 ms here, at about 21 fps = 47 ms with roughly 7 ms of that in the framebuffer write;
treat it as x50..x85). Averages assume 20 UI frames and 10 scene redraws a second.

| Case | Desktop | Pi Zero estimate |
|---|---|---|
| main screen before the scene existed (every frame) | 0.56 ms | 39 ms |
| parked, steady (cached blits) | 0.30 ms | 21 ms |
| driving, no vision | 0.30 ms + 0.06 ms per scene redraw | 23 ms average |
| driving, city at night, two lanes: lead, four lamp objects, four signs, low beam | 0.31 ms + 0.21 ms per redraw | 29 ms average |
| the same in rain | 0.31 ms + 0.22 ms per redraw | 29 ms average |
| forest at night in fog with high beam | 0.31 ms + 0.32 ms per redraw | 33 ms average |
| tunnel | 0.31 ms + 0.28 ms per redraw | 32 ms average |
| one car render (cache miss): camera step, door step or lamp change | 0.4..0.75 ms | 30..50 ms, once per sprite |
| a backdrop strip on a label change | 0.1..0.45 ms | 7..30 ms, once per (place, light, weather) |
| rain / snow tile, fog band, a beam sprite, a sign pictogram (first use) | 0.85 / 0.15 / 0.13 / 0.006 ms | 60 / 10 / 9 / 0.4 ms, once |
| first scene frame: mesh, 15 cameras, first car | 2.6 ms | about 0.2 s, once |
| import of `ui/scene` | 4.1 ms | about 0.3 s, after the first frame is shown, not during start-up |

### 10.3 Map layer cost

Desktop (same machine, one core, best of 5 x 3000): scene redraw 0.221 ms without a map, 0.252 ms with
next limit, far road, three lane boxes and pin (+0.031 ms); tunnel 0.295 -> 0.303 ms with exit distance
and mouth; `SceneDirector.update` 0.009 -> 0.029 ms per loop pass (+0.019 ms); `parse_map` 0.004 ms per
scene event for an unchanged block, 0.038 ms for a new one (2 per second). `tools/mfd_bench.py drive 15
--map` against the commit before: within the run-to-run noise of the laptop (CPU 2.9..3.2 % before,
3.3..3.6 % with the map; without a map 3.1 %).

Pi Zero estimate at x70 (not measured on the Pi): redraw +2.2 ms x 18 frames/s = 4.0 %, director +1.3 ms
x 19.5 passes/s = 2.6 %, parsing 0.25 ms x 10 + 2.7 ms x 2 = 0.8 %: about +7 % CPU while driving with a
usable map (41 % -> about 48 %, budget 60 %). Without a usable map the added work is one attribute test
per pass and one dictionary lookup per event. The signature of the scene gains `MapDirector.sig`
(distances in 10 m steps), which adds no redraws while driving (the scene redraws every frame then).

Rules that keep it there:

* the scene surface is redrawn only when its signature changes or while something animates, and then
  at most every `0.8 / fps_scene` s; a parked car costs one opaque 238 x 216 blit per frame;
* the own car is a colour-keyed (RLE) sprite cached per (camera step, door steps, lamps), 64 entries;
  the 15 camera steps of the swing are pre-rendered one per 0.4 s while the scene is steady, for
  the current lamps with stop lamps off and on, so the swing itself renders no car;
* backdrops are strips rendered once per label combination (six kept) and blitted with a pan offset;
  beam fans are one sprite per kind; rain and snow are one tile and one blit; fog is one band;
  sign pictograms are cached surfaces;
* halos are small pre-rendered sprites blitted additively; there is no per-pixel alpha and no
  full-surface blend anywhere;
* text: `ui/fonts.py::CrispFont.render` caches every rendered string per font (256 entries), for
  every screen of the UI. This took the six side panels from 0.34 ms to 0.18 ms a frame and is the
  largest single saving (the corner ticks of section 2 add about 0.03 ms back);
* the chase view projects nothing per point (section 5);
* `MainScreen` builds the scene after its first frame; importing `main_screen` no longer imports
  `ui/scene`;
* no numpy.

### 10.4 Road geometry cost (2026-11-17)

Desktop (same machine, best of 5 x 3000 redraws; `SceneRenderer._draw` alone):

| Picture | Redraw | Against the far road of 6.5 |
|---|---|---|
| vision only | 0.069 ms | |
| map: far road (6.5), no `geo` | 0.110 ms | |
| `geo`: lane to 300 m and one side road | 0.156 ms | +0.05 ms |
| `geo`: roundabout 30 m ahead with two arms | 0.234 ms | +0.12 ms |
| worst frame of the synthetic drive (on the ring, four arms) | 0.30 ms | +0.19 ms |

These are without the projection cache: the projected geometry is kept while the `geo` block is the same
object (10 scene events against up to 20 redraws a second), so about half of the redraws pay only the
polygons (0.05 ms). `parse_geo` 0.005 ms per event; one more attribute test per director pass.

Pi Zero estimate at x70 (**not measured on the Pi**; the MFD was off, the car parked): on an open road
+3.5 ms on every second redraw and +1.5 ms on the others, about +4 % CPU at 18 redraws a second; at a
roundabout (20-30 s) +8..13 ms on every second redraw, about +10..14 % CPU for that time, against the
budget of section 10.3 (about 48 % with a usable map, 60 % allowed). To measure on the Pi:
`tools/mfd_bench.py drive 30 --hz 10 --map` with a `geo` block in `MODS` (the demo timeline has none yet).
Without a usable map the added work is one attribute test per redraw.

### 10.5 Radar view cost (2026-11-23; 360-degree scope)

Desktop (i7-8850H, pygame-ce 2.5.8, dummy video driver; `radar_demo.py --bench` and best of 5 x 1000 redraws of the
picture alone). The demo's city street sends 16 objects all round (the `rd` cap; 6 of them remembered) and the
lead; up to five blocks.

| | Road view | Radar view (scope) |
|---|---|---|
| picture redraw, city street (16 targets, history dots, rings) | 0.32 ms | 0.34-0.39 ms |
| picture redraw, a threat pulls out / past parked rows / crossing traffic (8 targets) | | 0.37 / 0.33 / 0.31 ms |
| whole frame, driving (300 frames at 20 fps, one picture redraw per frame) | 1.28 ms | 1.40 ms |
| static layer (rim, rings, ticks, spokes, labels, own car) | | 0.7-1.1 ms, once per range (cached) |
| sweep composite (blit of the kept picture, 4 lines, targets / blocks / furniture blitted back) | | 0.03 ms |
| standing at the lights, nothing moving: frames needed | | 1.3 / s (the strip's own steps); with `radar_sweep` 5.3 / s |

The scope costs about the road view per redraw (the first, forward-only version: 0.19 ms; the scope draws twice as
many targets, their history and the remembered targets' rings, which are cached sprites: drawn pixel by pixel they
were the largest single cost). It redraws on the same rule (a target moved by about a pixel, a history dot was
added, a threat blinks; at most `fps_scene`); with nothing moving it costs nothing beyond the strip's own frames.
Pi Zero estimate (**not measured on the Pi**): this document gives two laptop-to-Pi factors. With the x70 of section
10.2 (treat as x50..x85), a radar redraw is about 25 ms (17-33 ms) against 22 ms for the road view; the Pi
measurements of section 10.1 (scene redraw 4.4 ms on the Pi) imply a smaller factor for the current code, which
would put it at 4-6 ms. The sweep adds no redraw while driving (it rides on the redraws: 0.03 ms here, about 2 ms at
x70) but 4-5 frames a second standing, each a cached-chrome frame (4 ms on the Pi, section 10.1) plus the composite:
about 25-30 ms of CPU a second, some 3 % of the Pi's core, for a picture that has not changed. That is why
`radar_sweep` is off by default. A range change adds one static layer (up to 1.1 ms here) at most every 4 s.

## 11. Demo and screenshots

```
python -m cyberpunk_computer.ui.scene.demo --shots OUT_DIR [--copy-to DIR]   # headless PNGs
python -m cyberpunk_computer.ui.scene.demo --live --scale 3                  # the timeline in a window
python -m cyberpunk_computer.ui.scene.demo --bench                           # frame cost incl. the simulation
```

`--shots` writes `NN_name.png` (native 480 x 240) and `NN_name@4x.png` for 94 cases (88..94, lane L42: the lead as a truck with a car and a bus in the left lane, as a bus, a van with a truck beside it, a motorbike with a cyclist at the edge, a cyclist; pedestrians at the edge and crossing with a cyclist on the left and no lead; a lead of unknown class drawn as the generic car with a van, a car and a pedestrian around it; 86: the junction approach of 84 as the backend sends it without a navigation route, plain boxes; 87: the same with a route active (L36); 84: turn arrows in the lane boxes before a signalled junction, the car in the middle lane; 85: turn arrows with the own lane unknown and the junction marked approximate by roadsense (L22); 82: a junction on dead reckoning, drawn approximate; 83: three lanes from the map with the own lane unknown and the middle one likely (2026-11-18); 70..79: the junction view as a crossroads with signals, a T-junction, five arms, a roundabout before and on the ring, a low-confidence path that shows nothing; the traffic light with a second signal group, an ambiguous choice and a light over another lane; the two last map cases moved to 80..81): the states of
section 4, the five lamp states on the road and three parked, 18 scenery variants covering every
place, light and weather label, four lane layouts, the top line with the speed switched back on, a full sign row, the cruise slot states, the three speed-limit provenance styles, 17 map-layer cases (55..71: next limit in the top line, at the roadside and in the `beside` variant, far road with a roundabout and switched off, three lane layouts from the map, tunnel exit in metres, kilometres and with the mouth in view, dead reckoning, a poor position, the road-number variants, synthetic position = no map) and `signs_legend`
with every pictogram. Shots 1..51 are byte-identical to the set before the map layer. `--copy-to` also writes the 4x images there as `<prefix>NN_name.png`
(`--prefix`, default `final_`).

Timeline (44 s): parked, doors open and close, READY and lamps, pull away, lead vehicle closing in,
limit sign and rules, left curve at night with street lamps, red light with the lead braking, stop,
the scene closes. Vehicle values go through the real state fields; the road goes in as
`roadsense_scene` events; `mods` override labels, signs, lamps and cruise for the variant shots. The
street lamps of the demo are simulated data for the `lamp` object kind (section 9).

Radar view (section 6.8):

```
python -m cyberpunk_computer.ui.scene.radar_demo --shots OUT_DIR [--scale 3]   # 15 PNGs at 1x and 3x
python -m cyberpunk_computer.ui.scene.radar_demo --bench                       # road view vs radar view, sweep
python -m cyberpunk_computer.ui.scene.radar_demo --live                        # window: SPACE toggles, 1-9 situation
```

The situations are built as chris-integrator `view` messages (`objects` the way the integrator fills it for the
road view, `around` for the radar view: an object out of a demo camera field of +-35 degrees is remembered, its
sigma growing 0.12 m/s; `radar_demo._track`) and pass the backend's `view_to_scene`, so caps and priorities apply
as on the car. Shots: the road view with the `RDR` button; the scope on a city street (lead, parked rows both
sides with the passed ones remembered behind, an oncoming car, a camera-only pedestrian, a cyclist with the
traffic), with a van standing on the path (obstacle), with a car pulling out of the parked row (threat, blink
phase on and off), at a pedestrian crossing, on an open road with a far camera-only lead, with the radar silent
(`NO RADAR DATA`) and 5 s later back in the road view; then 52 km/h past parked rows (seen ahead, remembered
beside and behind, an overtaken cyclist remembered), slowing for a junction with crossing traffic on both sides
(seen, coasting, remembered) and a car remembered behind, a pedestrian remembered 1 s and 5 s after leaving the
camera's field (its ring growing), `radar_centre = "ahead"` on the open road, and the sweep.

### 11.0 Where the map chain loses a junction (`tools/mfd_chain_replay.py`, 2026-11-18)

A roadsense drive-recorder session (or a replay of its `map` messages, roadsense `tools/map_replay.py --out`)
through roadsense's own derived topics (roadsense `tools/replay_lib.py`, api 2: `fused`, `lanes`, `view` with
`view.road`), the backend's `SceneBuilder` and the frontend's `MapDirector`, scored against hand-labelled junctions (CSV `source,stamp,kind,note`, stamp = camera frame seq):
for the 12 s before each junction it says which stage still knew it (position, usable map, junction announced,
scene event, MFD) and whether the schematic's distance matched the distance actually driven. Results on the
drives of 17 Nov: roadsense docs/lanes/L20-ego-lane-junctions.md.

```
~/projects/roadsense/.venv-models/bin/python tools/mfd_chain_replay.py ~/roadsense-rec/SESSION \
    --labels LABELS.junctions.csv [--map REPLAY.jsonl] [--roadsense ~/projects/roadsense] [--tuning '{"map_junction": false}']
```

![Junction ahead with signals](images/mfd_l20_junction.png) ![Roundabout, second exit](images/mfd_l20_roundabout.png)

![Three lanes, the car in the middle](images/mfd_l20_three_lanes_ego.png) ![Three lanes, own lane unknown, middle likely](images/mfd_l20_three_lanes_likely.png)

![Junction on dead reckoning: approximate](images/mfd_l20_junction_dead_reckoning.png)

### 11.1 Recorded map drives (`tools/mfd_map_drive.py`)

There is no GNSS source on the car yet, so the map elements are developed against roadsense's real map
daemon on the laptop:

```
.venv/bin/python tools/mfd_map_drive.py record --demo opole-rural --dropout 600:690 --out /tmp/rural.jsonl.gz
.venv-fe/bin/python tools/mfd_map_drive.py events /tmp/rural.jsonl.gz
.venv-fe/bin/python tools/mfd_map_drive.py render /tmp/rural.jsonl.gz --at 100 --frames 6 --every 3 --out DIR --name seq
```

`record` starts roadsense's fake camera daemons, the real `mapd` on the Poland pack and the real api, runs
roadsense's `tools/synth_drive.py` in real time and writes the api's `fused` and `map` WebSocket messages.
`render` replays them through the backend's `SceneBuilder` into the real `MainScreen`. The recording is
flagged synthetic, which the screen ignores, so `render` re-labels it as a real receiver (`--synthetic`
leaves it flagged: the vision-only picture); the fake camera's constant 50 sign is taken out of the fused
limit; the camera's lanes are derived from the map's own shape for the first 100 m (`--camera straight`:
a straight camera road). `--drop T0:T1` withholds the map messages of a window, `--tuning` takes overrides.
Drives recorded 2026-11-15: `warsaw-s2-tunnel` (S2 with the 2.3 km tunnel), `opole-rural` (30 km, fix
lost 600..690 s), `warsaw-city`, `krakow-city`. Sequences from them: filedrop gallery `set=mfdmap`.

A recording of roadsense's `tools/roadgeom_drive.py --network tour --out REC` (a made-up network: a bend,
a crossroads with signals, a roundabout, a side road; a synthetic camera with limited reach) carries the
camera side too (`road`, `lanes`, `view`): `render` replays it as it is, so the picture shows what
roadsense's fusion gives, including the moments it withholds the map. `--synthetic` on such a recording is
the "no GPS" picture. Sequences: filedrop gallery `set=l17road`.

What the recordings showed: on S2 and on the open road the map is steady (match 0.9..1.0); in the two
city centres the match confidence is under 0.5 most of the time, so the map elements are mostly absent
there; in the tunnel the position is dead-reckoned with the error growing to 43 m at the exit.

## 12. Tunables (`ui/scene/tuning.py`)

One class, `Tuning`, holds every setting of how much the scene shows; each is read where the thing
is drawn. Override without editing code: a JSON object with any of these names in
`mfd_scene_tuning.json` next to `user_settings.json` (or the file named by the environment variable
`MFD_SCENE_TUNING`), read when the scene is built (UI start). Unknown names and wrong types are
ignored and logged.

| Name | Default | Meaning |
|---|---|---|
| `show_speed` | false | speed, gear and the `SET nn` chip in the scene's top-left corner; the signs then use a row below instead of the top line |
| `signs_max_on` | 6 | rules in effect shown (as many of them as fit); the rest become `+n` |
| `signs_max_ahead` | 3 | warning signs shown, nearest first |
| `warning_max_m` | 400 | a warning is shown while its hazard is expected within this distance (m) |
| `sign_hold_s` | 4.0 | rules and warnings stay this long after the feed stops carrying them (0 = drop at once) |
| `gap_show_below_s` | 2.5 | the time gap to the lead is shown when shorter (99 = always, 0 = never) |
| `closing_show_kmh` | 5.0 | closing / opening speed and its arrow are shown from this difference (999 = never) |
| `lead_brackets` | true | target brackets around the lead vehicle |
| `lane_neighbours` | true | draw the neighbouring lane surfaces when their lines are seen (section 6.4) |
| `lane_neighbour_min_prob` | 0.5 | probability from which an outer lane line counts |
| `lane_indicator` | true | the lane boxes bottom-right (only with a neighbouring lane) |
| `scenery_brightness` | 0.40 | backdrop brightness, 0..1 |
| `scenery_band_px` | 34 | rows of the backdrop kept above the horizon (0 = the whole strip, 68 rows) |
| `roadside` | `sparse` | `off`, `sparse` (marker posts on open roads, one tree row in a forest), `normal` (also a second tree row and parking bays) |
| `grid_brightness` | 0.45 | floor grid on the road |
| `pad_brightness` | 0.55 | floor grid under the parked car |
| `edge_brightness` | 0.5 | road edges |
| `enclosure_brightness` | 0.6 | tunnel and car-park frames |
| `weather_density` | 0.5 | share of rain streaks / snow flakes drawn |
| `weather_brightness` | 0.45 | their brightness |
| `fog_band` | true | the dithered fog band |
| `beam_style` | `outline` | `outline`, `hatch_light`, `hatch`, `off` (section 6.1) |
| `path_chevrons` | false | the model's planned path as chevrons in the lane |
| `lamp_chips` | `high` | `none`, `high` (only the high-beam chip), `all` (POS / LOW / HIGH / FOG) |
| `map_limit` | true | the limit sign from the map layer's fused value when the map is usable (section 4); false = the camera-only limit |
| `map_mark` | true | the map pin under the link LED (section 6.5) |
| `map_next_limit` | `ahead` | the next speed limit with its distance: `ahead` (first in the top line), `beside` (left of the limit sign), `off` |
| `map_next_limit_road` | true | the next limit also as a sign at the roadside within 100 m |
| `map_far_road` | true | the road beyond camera range |
| `map_tunnel` | true | tunnel exit distance and the tunnel's mouth |
| `map_lanes` | true | lane boxes and the oncoming tint from the map |
| `road_geo` | true | the road picture continues on the map: lane beyond the camera, side roads, roundabout as a ring (section 6.7); nothing without roadsense's `view.road` and a usable map |
| `road_geo_way` | true | ... a side road chosen by the turn signal drawn as the way on |
| `map_junction` | true | the junction / roundabout ahead as a schematic at the left edge (section 6.6); false before 2026-11-18 |
| `map_junction_hacc_share` | 0.4 | ... also while the position error is at most this share of its distance, drawn approximate (amber frame, `~` distance) |
| `map_junction_m` | 250 | ... from this distance |
| `map_junction_way` | true | ... with the most likely way on marked (arrow, exit number); false = all arms alike |
| `map_junction_name` | true | ... with the number or name of the road the way on takes |
| `light_uncertain` | true | `?` beside the traffic light when roadsense marks its lane assignment ambiguous |
| `light_alt` | true | the other signal group as a small dim head on its side |
| `map_road_label` | `off` | road number after a change: `off`, `ref`, `name` |
| `map_road_label_s` | 8.0 | how long it shows |
| `map_ahead_s` / `map_ahead_min_m` / `map_ahead_max_m` | 12.0 / 150 / 400 | the next limit appears this many seconds of driving ahead, bounded in metres |
| `map_min_match` | 0.55 | match confidence (3 s average) the map elements need; they go 0.15 below (0.7 before 2026-11-18) |
| `map_hold_s` | 2.5 | elements stay this long through a map dropout |
| `map_min_conf` | 0.5 | confidence from which the next limit and the lanes are shown |
| `map_path_min_conf` | 0.6 | the far road ends at the first real junction below this |
| `map_max_hacc_m` | 20.0 | position accuracy needed for distances and the far road |
| `map_far_disagree_m` | 8.0 | camera / map difference per 100 m that hides the far road |
| `map_far_max_m` | 600 | reach of the far road |
| `cruise_chip` | true | `SET nn` beside the speed while cruise is engaged (with `show_speed`; the cruise slot of the strip shows it always) |
| `radar_view` | true | the `RDR` / `ROAD` button bottom-right of the road view and the radar view behind it (section 6.8); false: no button, the lane boxes back in the corner |
| `radar_fallback_s` | 5.0 | with the radar view chosen, the road view comes back after this long without radar data (and the radar view with the data) |
| `radar_centre` | `centre` | `centre`: the car in the middle of the scope; `ahead`: at 60 and 80 m the centre moves down to row 150 (more picture ahead, less behind) |
| `radar_trail` | true | history dots behind moving seen targets |
| `radar_sweep` | false | the stepped sweep line with its afterglow (section 6.8; costs 4-5 frames a second standing, section 10.5) |
| `side_ticks` | true | corner ticks on the six side panels |
| `ambient_panel` | `plain` | `plain` or `level` (section 2) |
| `fps_scene` | 20.0 | scene redraws per second while it animates (driving, camera swing, doors), and the UI loop rate meanwhile (section 10) |
| `fps_loop` | 10.0 | UI loop rate while nothing moves and nobody uses the screen (input and link polling; never above `fps_scene`) |
| `fps_touch` | 20.0 | frames per second while the screen is used (touch, MFD buttons, drags) and the loop rate then |
| `fps_pulse` | 5.0 | frames per second while a panel only pulses (focus shown, edit mode) |
| `fps_idle` | 1.0 | refresh rate when nothing changed |
| `touch_hold_s` | 2.0 | the touch rate holds this long after the last input |

The fuller look of the earlier version is `{"show_speed": true, "signs_max_on": 6, "signs_max_ahead": 3,
"gap_show_below_s": 99, "closing_show_kmh": 0, "scenery_brightness": 1, "scenery_band_px": 0,
"roadside": "normal", "grid_brightness": 1, "edge_brightness": 1, "enclosure_brightness": 1,
"weather_density": 1, "weather_brightness": 1, "beam_style": "hatch", "path_chevrons": true,
"lamp_chips": "all"}`.

## 13. Type sizes

Rule: what the driver reads at a glance is Terminus 14 or larger (the size of the values in the
side panels); the 8 px pixel font is only for captions of the kind the panels use it for (`VOL`,
`IN`, `RPM`). Audit of the centre and the strip at native size:

| Text | Was | Verdict | Now |
|---|---|---|---|
| speed | Terminus 28 | fine | unchanged |
| gear letter, limit digits | Terminus 14 / 16 | fine | unchanged |
| lead distance | Terminus 16 | fine | unchanged |
| `km/h`, the `m` after the lead distance | 04B03 8 | captions, like the panels' labels | unchanged |
| time gap `2.0s` | 04B03 8 | a value: too small | Terminus 14, shown only when short |
| closing / opening speed | 04B03 8 | a value: too small | Terminus 14 with the arrow, shown from 5 km/h |
| warning distance `80m` | 04B03 8 | too small | Terminus 14 number beside the sign (metres implied) |
| traffic-light distance `36m` | 04B03 8 | too small | Terminus 14 number |
| `+n` more rules | 04B03 8 | too small | Terminus 14 |
| `L` / `R` beside a one-sided rule | 04B03 8 | too small | replaced by a drawn pointer under the sign |
| `?` on an uncertain sign | 04B03 8 | too small | replaced by an amber corner flag |
| sign-code plate (`B13`) | 04B03 8 | too small | Terminus 14 on a plate as wide as the text |
| lamp chips `POS LOW HIGH FOG` | 04B03 8 | too small | Terminus 14 chips (18 px tall); only `HIGH` by default |
| `SET nn` cruise chip | 04B03 8 | too small | Terminus 14 chip |
| perception status (`VISION OFF`, `NO ROAD DATA`, `NO SIGNAL`, `SIGNAL LOST`) | 04B03 8 | too small | Terminus 14 chip |
| parked: `READY` / `ACC` / `OFF` / `ICE`, lamp chips | 04B03 8 | too small | Terminus 14 chips |
| parked: `DOORS CLOSED`, `OPEN ...` door list | 04B03 8 | too small | Terminus 14; names shortened to `DRIVER PASS REAR` (`RL` `RR` `BACK` with per-door data) so the line fits |
| parked: `NHW20` tag | 04B03 8 | decoration, unreadable | dropped |
| strip: cruise state `OFF` / `READY` / `ON` | 04B03 8 | a value: too small | Terminus 14 |
| strip: set speed, HV power | Terminus 14 | fine | unchanged |
| strip: `ICE` / `EV` / `CHG` | 04B03 8 | too small | Terminus 14 |
| strip: `M` (memory speed) | 04B03 8 | too small | replaced by a bar over the dim digits |
| strip captions `CRUISE`, `HV kW` | 04B03 8 | captions | unchanged, above the values |

