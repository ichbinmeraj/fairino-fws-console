# Changelog

All notable changes to `fairino-fws-console` are recorded here. The format
follows [Keep a Changelog](https://keepachangelog.com/); the project follows
[Semantic Versioning](https://semver.org/) once it reaches 1.0.

## [Unreleased]

### Changed
- Robot panel (`fws-panel`) now uses the ABB paint panel's own stylesheet and layout: the same sidebar with logos, user and role badge, the TCP and joints strip along the top, the green overview hero and status cards, and the ABB card headers and buttons. The tab order, greyed "not on this robot" items, sign-in and stop are unchanged; the stop stays labelled Stop, not E-stop.

### Added
- Robot panel Camera tab: the camera's sound (one-time listen ticket, MP3 through ffmpeg, logged) and its own settings for admins and engineers (video stream resolution, frame rate, bitrate and codec, and picture brightness, contrast, saturation and sharpness, checked against the camera's limits and logged), as on the portal's Cameras tab. `"audio": true` in the camera file turns sound on.
- Robot panel (fws-panel): the cell's network PTZ camera for the Camera tab, laid out like the ABB panel's Camera tab. `fws_panel/web/camera.js` (`cameraTab(root, api)`) shows the live picture (SD snapshots, HD through ffmpeg when installed), a pan/tilt/zoom pad with speed, Home, the pan/tilt position, a snapshot download and the link state. The panel keeps the camera's login on the robot's computer (`fws-panel serve --camera-file`, see `fws_panel/camera.py`) and serves `/api/camera`, `/api/camera/frame`, `/api/camera/position` and `/api/camera/ptz`. Anyone signed in watches, operators and up move it, admins and engineers set Home. A move stops by itself 0.8 s after its last renewal.
- Controller tab, Power-up group: the loaded program, whether the controller loads one by itself at power-up (the "read power-up setting" button, about 15 s), and which configurable inputs can start the arm. Needs fairino-fws #66.
- Controller tab, Versions and Upgrade groups: robot software, QNX and the firmware of every board, the path to the site's target release, what changes on the way, and the checks before and after. Shows whether installing from FWS is on, staged packages and the last install. Joint-drive firmware stays outside FWS. Needs fairino-fws #68.

- Controller card: a "support bundle" button saves one zip for a bug report (fairino-fws #62). An older gateway says so plainly.

- System and Lua tabs ask a controller service (shell, qconn, Lua validator) only when the gateway has it switched on. The 403 answers no longer show as errors in the browser log, and the card says which setting turns the service on.
- Controller card: shows where live status comes from. On CNDE (robot software 3.9.5 and later, FWS `telemetry_source` auto or cnde) it reads "fields by name", lists any fields the firmware refused, and counts dropped frames. On 8083 it says why: either the controller has no CNDE, or 8083 was chosen.

### Added (force block way back, sensor drift)
- Force card: "Allow one verify run" and "Verify passed" next to
  "Controller was restarted" (fairino-fws #50). A force-motion block can
  now be cleared by one small in-air move under force control that ends
  with no force fault, instead of only by a controller restart. A block set
  by hand reads "(set by hand)".
- Wrist F/T card: a drift line from GET /force/drift, every 10 s. Green
  under 1 N, amber from 1 N, red "Zero again" from 2 N; away from the zero
  pose it says why drift cannot be measured there.

### Changed (sander state and fault bursts)
- Sander card: a silent status feed now reads "state UNKNOWN" in red and,
  when the sander was last commanded on, says it may still be spinning
  (fairino-fws #47: a lost link is never off). An output-switched sander
  with no record shows "no record — unknown" instead of "commanded off",
  and a record from before a gateway restart says so.
- A fault that replaces another (fairino-fws #48, `fault.followed`, e.g.
  1/20 then 1/149) is logged and toasted with the first named as the
  likely cause, and refreshes the Faults tab.

### Added (the controller's own log on the Faults tab)
- A "Controller's own log" card on the Faults tab lists the log the
  gateway keeps for each fault (fairino-fws fault evidence): the fault,
  when, and how many lines name a fault or an error. A row opens those
  lines and the linked flight recording, and saves the whole archive.
  "Fetch now" asks why (audited) and fetches it; it is a read. A fetch the
  controller refused while faulted shows as waiting for the fault to clear.
  The list refreshes on a fault and again 12 s later, once the log is in.

### Added (force motion blocked after a force-limit fault)
- The force card now also shows the gateway's force-motion block
  (fairino-fws #42): after a force-limit fault, programs that move with
  force control on are refused until the controller is restarted, because
  the FR20's planner gave such moves a wrong first target until then. A
  "Controller was restarted" button clears it after asking who restarted
  it and when (recorded in the audit log); it sends nothing to the robot.
- The Controller tab gains a "Moves with force control on" row: allowed,
  or BLOCKED with the fault and what to do.

### Added (a Controller tab)
- One place for what the controller is and how far to trust it, since the
  FR20 has no teach pendant: robot software and where it is proven, call
  shapes that do not fit this firmware, the status frame's layout, rate and
  unconfirmed fields, the stops that work without the gateway (the
  controller's comms-loss stop and the program heartbeat), the force-control
  mode, and calls that held the controller up. A route an older gateway
  lacks shows "not reported", never as fine.

### Added (how far a fault's meaning can be trusted)
- The Faults tab tags each meaning with the gateway's certainty for this
  robot software (fairino-fws #39): seen on our robots, documented,
  "3.9.2 meaning, uncertain", or "meaning unknown". A code the firmware's
  own manual does not list (1/149 on the FR20's 3.8.1.1) shows no 3.9.2
  label: that text is set aside and marked as another firmware's, and what
  was seen on site is shown instead. An older gateway renders as before.

### Added (force control the controller may still have on)
- A warning card under the fault banner when the gateway says force control
  may still be on after a force fault (`GET /api/v1/force/control`,
  fairino-fws #37), with a "Switch force control off" button. The button
  runs the gateway's one-line, no-motion off program after a confirmation,
  and is disabled with the reason where the robot software has no measured
  off command. An older gateway has no such route and the card stays
  hidden. The card does not claim this fixes 1/149: that cause is open.

### Added (the robot panel, as its own app)
- `fws-panel`: the cell's robot panel, separate from the console. It runs
  on its own port (8100) beside the gateway, has its own sign-in with
  operator, admin, engineer and viewer roles (`POST /api/login`, like the
  ABB and FR5 panels) and a Users tab to manage them. It holds the gateway
  key itself and forwards only an allowlist of task and setup requests,
  by role; development tools (program upload and delete, files, raw SDK
  calls, limits, the workflow policy) are refused. The page keeps the
  shared fifteen-tab layout taken from the ABB paint cell's panel, with
  missing features greyed in place.

### Removed
- `/console/panel/`, the first version of the robot panel inside the
  console. The console and the panel are now separate apps with no links
  between them.

### Added (the global speed on the path card)
- Measured on the FR20: Play's percentage multiplies the robot's global
  speed. 25% of 5% made a 20.8 s path take 22 minutes. The card now shows
  the global speed last set through the gateway with its age, lets it be
  set, and says the resulting speed and duration before Play.

### Fixed (reads of tool inputs that do not exist)
- The I/O panel read tool digital inputs 0 to 3; the flange has 0 and 1.
  Observed on the FR20, one coincidence and not proof: a read of index 3
  answered error 75 in the second the controller raised a 7/7 fault.

### Fixed (a replay the panel cannot stop)
- Measured on the FR20: in one very slow replay the controller answered no
  command, stops included, until it ended. The path card said "The header
  Stop always works". It now says to count on the E-stop or the pendant,
  and shows a banner for as long as the gateway follows one, in red when
  the controller is not answering or a sent stop has not ended it.

### Security
- The API key is no longer put in the WebSocket URL (`/ws/state?key=...`,
  `/ws/events?key=...`), where every access log on the way recorded it. It is
  sent as WebSocket subprotocols instead. Needs a gateway that accepts them.
  **Replace any key that was used with an earlier console.**

### Added
- **Record and replay a hand-guided path** (Teach tab, under Hand-guide).
  Record by hand starts hand-guiding and has the controller record the path
  until Stop recording. Play replays the controller's recording from its
  start, after the gateway's own checks and confirmation. Preview in 3D
  shows the gateway's copy as a ghost; Go to start uses the existing go-to
  move. Needs a gateway with `/api/v1/handguide/recordings`; on an older
  one the card says so. Not yet tried on a real arm.

### Fixed
- Play on a recorded hand-guided path looked dead when the gateway refused
  it: the reason was only a passing message. The card now lists what is in
  the way before Play is pressed (go-to off, not AUTO, hand-guiding on, arm
  not at the start), with a button to switch go-to on.
- The 3D view drew no tool: with the arm's body shown, only a dashed line
  marked the TCP. The active tool is now drawn as a body from the flange to
  the TCP, built from the tool frame's offset, and it follows a change of
  tool or offset. The length and direction are the controller's; the widths
  are a stand-in, not a measured tool.
- The console stuck at "connecting…": a merge-conflict marker was left in
  `js/sander.js`, so the page's script did not load. Removed; a test and a CI
  step now check that no marker is shipped and that every module parses.
- Buttons follow the live state instead of switching on whenever control is
  held: Run needs a loaded program and nothing running, Pause a running
  program, Resume a paused one, and the sander's Start is off while its
  status feed is down, it reports a fault, or dust extraction is not proven.
  Each says why in its tooltip. Stop buttons are never blocked.
- Deleting an uploaded program asks first.
- The Programs tab no longer reads the controller's file list again after
  run, pause, resume and stop.
- The Audit tab shows the date with the time.
- Text fields written without a `type` (point name, program name, sequence
  name and others) now look like the other fields instead of the browser's
  grey box.
- Messages no longer cover the Master card on the Operate tab, where the
  "control lost" message sat on the Take control button it asks for.
- A jog the controller refuses with a bare error code now also says when
  arm power is not known to be on, and the note stays for 8 s.
- On a phone the 3D view's toolbar wraps instead of running off the screen.
- **Stop works without control.** The header Stop button and Esc were
  disabled until someone took control, and the Programs tab's Stop too,
  although the gateway's stop routes need no control and no key. They now
  always work (except on a read-only gateway, which refuses every command).
- The header Stop now reads the gateway's answer: it says so when part of
  the stop failed, when fresh telemetry has not confirmed standstill, and
  when the request did not get through.
- A robot frame older than 0.5 s is no longer shown as live. The gateway
  repeats its last frame at 10 Hz with its age; the console now shows
  "robot data old", dims the values and covers the 3D view.
- The jog pad is no longer squeezed to a sliver when the sander card is
  shown. The column beside the 3D view now scrolls as one piece and no card
  in it shrinks; the sander card is shorter.
- A control lease that ran out because the page was hidden, frozen or behind
  a locked screen now says so, with how long the page was not running, and
  the lease is checked the moment the page is visible again. Control is not
  taken back automatically.

### Added
- **Sander card** on the Operate tab, above the jog pad (`js/sander.js`):
  speed, Start with a confirmation, a Stop button that works without
  control, and the sander's own live state (running or stopped, speed,
  temperature, faults). Shown only when the gateway has a sander set up.
  Needs a gateway with `/api/v1/sanding/sander`.
- **Hand-guide card** at the top of the Teach tab (`js/handguide.js`): one
  Start button, a Stop button that works without control, the controller's
  own state, how long the session has run and for whom, the reasons entering
  is blocked, the payload warning, why the last session ended, and a Record
  point button that can append the point to a waypoint sequence. Replaces the
  experimental drag-teach block. Needs a gateway with `/api/v1/handguide`.

### Changed
- **Named inputs and outputs** on the I/O tab now read and edit the gateway's
  one signal map (`/api/v1/io/signals`) and switch outputs with
  `PUT /api/v1/signals/{name}`. The card shows Modbus signals too, can remove
  a name, and shows a value as unknown unless the gateway trusts it. Needs a
  gateway without `/api/v1/io/map`.

### Added
- **Teach → Waypoint sequences**: build an ordered list over the taught
  points (moves, arcs, waits, input waits, outputs, repeat blocks, counters,
  pauses), preview it as a ghost, and have the gateway generate and upload
  the program.
- **Teach → go to / return home**: per-point "go to", a home point, and the
  switch for go-to, all through the gateway's guarded routes and its workflow
  policy.
- **Programs → Release**: lint, path check, preview and approval for the
  exact version on the controller, with the release mode shown and
  changeable (name and reason required).
- **Programs → Run monitor**: the program source with the current line
  marked while it runs, speed override buttons that respect the approved
  cap, and "Make step copy".
- **I/O → Named inputs and outputs**: names, hazard marking, live values
  where the firmware reports them, and a warning for hazard outputs the stop
  routine does not cover.

### Changed
- Free-drive uses the gateway's guarded route. It shows the payload in use
  before entering, and Exit no longer needs the control lease.

### Fixed
- Deleting a taught point called a client method that does not exist, so the
  delete never reached the gateway.

### Added

- **A Setup tab: tool point, work frame and payload, taught at the cell.**
  Three guided cards in the order they depend on each other. Payload: list
  the parts bolted to the flange and the gateway adds them up and checks the
  total against the arm. Tool point: touch one fixed pointer from four or
  more directions, pressing Capture each time; the fit, the per-point misfit
  and plain advice ("re-touch point 3") update after every point, and an
  optional pair of straight moves teaches the tool's direction. Work frame:
  three touches with a saved tool.

  The panel never moves the arm and never does the arithmetic: Capture asks
  the gateway where the flange is (the gateway refuses a moving arm), and
  every number shown is the gateway's own answer from
  `/api/v1/setup/*/solve`. "Capture while jogging" pins the next Capture
  button over the Operate tab, so teaching is not a tab switch per point.
  Points in progress survive a reload (sessionStorage); saved data lives only
  in the gateway's cell model (`/api/v1/cell`).

  Saving is not writing to the robot. Each saved entry has its own **Write to
  robot** button, behind a dialog that states what will change and collects a
  reason. The result is shown as it is: read back, read back and different,
  or not readable on this firmware. The top card puts the controller's active
  tool, frame and payload next to the cell model and flags drift. Needs a
  gateway with the setup routes; an older one gets a plain notice instead of
  three broken wizards.

- **Zones on the 3D stage.** A **Zones** button opens a drawer over the
  stage for the cell's tables, columns, walls and floor (and a box to stay
  inside). Zones are the gateway's data (`/api/v1/zones`); the console draws
  them over the arm, shows the live clearance to each and the link that is
  closest, turns a zone red while the arm is inside it, and edits them with
  numbers or by jogging the TCP to a centre, a surface or two opposite
  corners. Changing, switching off or deleting a zone asks for a reason,
  which the gateway records. **Show body** draws the capsules the gateway
  checks with, so an estimated body can be compared with the real arm. The
  drawer states that this is the gateway's operational check and not a
  safety function, names the controller-side layer, and says so when zones
  are drawn but not enforced. A refused jog shows the gateway's own reason.
- **A measured FR20 model** and a primitive body for it.

- **An AUTO / MANUAL mode toggle on the Operate panel.** The controller
  silently ignores program starts while it is in manual mode — nothing
  fails, nothing runs — so the mode has to be visible before the Run button
  can be trusted. The Master panel gains an AUTO | MANUAL segmented control
  beside Arm power, a MODE annunciator in the header (mirrored into the
  narrow-layout strip), and palette actions for both switches.

  The mode is not in the telemetry frame, so it is read from
  `GET /api/v1/robot/mode` — at boot, after every mode set, and after an
  enable command (the gateway's enable path forces manual on the wire). A
  gateway that cannot observe the controller's mode answers `null`, and an
  older gateway without the endpoint 404s; both render as an explicit
  third **Unknown** state — dashed frame, neither segment lit — never a
  confident default. Switching goes through `PUT /api/v1/robot/mode` under
  the same control lease as jog and enable, carries the same upfront
  `confirm` as enable (auto mode arms remote program starts), and the
  toggle locks out while a program is running.

- Live mode state requires a `fairino-fws` gateway exposing
  `GET`/`PUT /api/v1/robot/mode`; against older gateways the toggle shows
  Unknown and says so once in the activity log.

## [0.1.0a2] — 2026-08-15

### Added

- **The console reacts to pushed events.** It opens the gateway's
  `/ws/events` socket alongside the telemetry one, so a fault latching, the
  telemetry link dropping, or the flight recorder saving a dump reaches the
  operator the moment it happens rather than on the next sample.

  The one that matters most is the **watchdog stop**: the gateway halting
  the arm because a client stopped renewing its lease previously had no way
  to reach a person at all. It now raises a sticky alert naming the client
  that vanished.

  A separate socket from telemetry on purpose — they fail differently, and a
  console that loses its event feed should still show live joint positions
  rather than going dark. The key is read at connect time and the socket
  reconnects when it changes, since a WebSocket carries its key in the URL.

- Requires `fairino-fws>=0.1.0a8` for the event stream.

## [0.1.0a1] — 2026-08-15

### Changed

- **Taught points live on the gateway now**, not in this browser. A taught
  point is production data; in `localStorage` it died with a browser
  profile, could not be reviewed or backed up, and no API client or CI job
  could see it. The Teach panel reads and writes `/api/v1/poses`, and
  migrates anything a previous version left behind on first load — clearing
  the local copy only once every point is safely elsewhere.

  Capture is the gateway's job too: it takes one telemetry frame, so a
  pose's joint and Cartesian halves cannot disagree, and it refuses a stale
  frame rather than recording where the arm used to be.

- Whole-program generation moved to `POST /api/v1/poses/program`, which owns
  the MoveJ prototype and asserts its probed arity. The console's own
  generator is gone: two copies of that knowledge is how they drift.

- Requires `fairino-fws>=0.1.0a5`.

### Added

- Teach panel: a **Reset to base** button on the work object card — one
  click returns the frame to the identity (all-zero offset in ref 0),
  through the same gateway confirm flow as defining it. Previously the only
  way back was hand-typing six zeros.

## [0.1.0a0] — 2026-08-15

First release: an optional operator + developer console for
[FWS](https://github.com/ichbinmeraj/fairino-fws), served by the gateway
itself at `/console`.

### Operator surface

- Live telemetry at 10 Hz over the gateway WebSocket: joints, TCP pose,
  force/torque, joint torques, fault and program state.
- A 3D arm view rendered on the GPU (WebGL2 in a Web Worker) with a
  full-2D-canvas fallback for browsers without OffscreenCanvas. Turntable
  orbit about the base, six fixed viewpoints, wheel/pinch zoom.
- The kinematic model is **measured**, not assumed: fitted against the
  controller's own `GetForwardKin` (0.00 mm RMS over 59 poses) and
  re-checked against the reported TCP every frame; the badge states the
  disagreement in millimetres and names the cause when it cannot compare.
- Joint and Cartesian jogging with per-joint limit headroom, gated by the
  control lease with an auto-renewing countdown.
- Faults with a searchable error-code table, programs (upload, load, select,
  validate against the controller's own Lua compiler, run/pause/resume/stop),
  I/O, force, capabilities with re-probe, and the audit trail.

### Developer surface

- **API** — an explorer generated from the gateway's `/openapi.json`, so it
  reaches every operation the gateway exposes and picks up new ones without
  a console change. Fill parameters and a schema-built body, send, read the
  response with timing, or copy the call as `curl`.
- **Commands** — the wire-command registry, filterable by danger class and
  kind, with wire arguments, hazards and the invoke policy matrix; invoke
  directly.
- **Lua** — the function catalogue, manual sections, the RPC↔Lua bridge, the
  argument-order conflicts, this firmware's absent functions, and an
  on-controller compile box.
- **Files**, **System**, **Config** — controller filesystem, compile
  verdicts, backups; health, boot/recovery, services, processes, shell,
  guarded lifecycle; and every robot setting.
- A command palette (Cmd/Ctrl-K) over panels, actions, endpoints and
  commands; a keyboard model (`?` sheet, `g`+`n` jumps); styled modal
  dialogs replacing native `confirm`/`prompt`.

### Added

- **Sim run — dry-run motion in the 3D view, robot untouched.** Teach's
  *Sim run* animates a translucent dashed ghost (labelled SIM) through the
  taught points; Develop's *Sim* does the same for a program's literal-pose
  MoveJ/MoveL lines (named-point moves are counted and reported as
  not-simulated — they resolve inside the controller). The ghost is driven
  by the same measured kinematic model as the live arm, over the live arm;
  the whole sim path is API-free by construction and a test pins that it
  can never send a robot command. (Full-stack simulation without hardware
  is unchanged: `fws-console --simulator`.)
- **Teach — points, frames and work objects, as this gateway actually
  supports them.** Capture the live pose into a console-side point store
  (this firmware has no per-point write: no RPC exists and the Lua path is a
  confirmed silent no-op — the panel says so instead of pretending);
  generate a program from taught points using literal-pose MoveJ/MoveL
  (manual prototypes, arity-verified on this firmware — literal poses keep
  the gateway's path pre-flight working); read named points from the
  controller's own teaching database (`GetRobotTeachingPoint`,
  hardware-verified; 143 = no such point); move whole point tables
  (download / readback-verified restore / switch); define tool frames
  (1–15) and work object frames (0–14) with a "use current TCP" capture;
  and an experimental, honestly-labelled drag-teach toggle with true-state
  polling. The console lease now also holds the `config` domain so frame
  and table writes work under the same Take control.
- **Stage fullscreen.** The expand button now does what its icon promises:
  true fullscreen of the 3D stage (it previously re-framed an already
  framed arm — a visible no-op). The icon swaps to a compress glyph,
  Escape exits natively — and a guard keeps that Escape from reaching the
  Esc=STOP shortcut, so leaving fullscreen can never halt a running
  program.
- **3D view, product-grade.** Contact shadows anchor the arm to the floor;
  the ground grid gained hierarchy (axis lines, edge fade, close-zoom
  minors); the TCP trail fades with age, tapers, and carries a head dot; a
  dashed plumb line and a flange triad make height and orientation legible;
  a screen-fixed corner gizmo replaces the occluding in-scene axis labels;
  the key light is camera-locked so the arm never goes flat when orbited;
  view presets fly (250 ms ease, cancelled instantly by a grab — the drag
  mapping itself is untouched) and solve their framing at the target
  orbit; hovering a jog row rings and tints the joint it drives; a
  near-plane clamp removes mirrored-line artifacts at close zoom; worker
  render errors now actually reach the page (the old channel was dead);
  HiDPI screens get full-resolution GL and line layers.

- **Develop — a workbench for writing and testing programs.** The
  edit → compile → load → run → watch loop lived across four tabs and the
  console could not edit at all; now one view holds the controller's program
  directory, a hand-rolled Lua editor (highlight overlay, line numbers,
  Tab-inserts-spaces, Ctrl+S), Save that uploads to the controller with md5
  verification, Check that compiles on the controller, Load/Run/Stop with
  the gateway's confirm flow, and a live strip — joints, TCP, |F|, fault,
  execution state — beside the code. No editor dependency ships: the
  highlighter is a single escaped-token pass, in keeping with the no-CDN
  air-gap rule.
- **Programs — browse and download what is already on the controller.** The
  panel now defaults to the controller's real `.lua` directory (read over FTP;
  the controller's own listing RPC is quarantined because it can wedge the
  channel), with a toggle back to the gateway's own upload index. Every
  program has a **download** button that saves the file locally — previously
  the panel showed only files uploaded through this gateway, so programs put
  on the controller by the teach pendant were invisible.

### Robustness

Hardening found by driving every panel against a live FR5 (firmware
v3.8.5.1), not only the simulator:

- **I/O** — a whole read family that answers the same error for every channel
  (a faulted controller returns `error 14` for all of `GetDI`) now collapses
  to one line stating the reason, instead of a wall of red `DI? …DI?` tags
  that read as a hardware fault. A family the firmware genuinely lacks says so
  once; partial results still show one tag per channel.
- **Force** — the payload card renders the mismatch object and its prose
  (consequence, how-to-fix) as wrapped text in a bordered block, instead of a
  single `JSON.stringify` line that ran off the card's right edge.
- **Capabilities** — long RPC method names wrap and the available/absent tag
  is pinned to an always-visible column; previously a long name shoved the tag
  off the card and clipped it.
- **Requests** — a request that times out is reported as "the gateway did not
  answer within Ns" (it may be a slow FTP transfer or service probe), no
  longer as the misleading "cannot reach gateway"; a caller-cancelled request
  is not surfaced as an error at all. FTP- and shell-backed calls are given
  timeouts that reach the gateway's own, so a slow-but-fine controller call no
  longer aborts client-side.

### Accessibility

- Every text token meets WCAG AA 4.5:1 against both surfaces in both themes,
  verified by a test that re-derives the ratios from the stylesheet.
- Skip link, per-panel document titles, focus moved into the selected panel,
  reduced-motion support.

### Requires

- `fairino-fws >= 0.1.0a1` — the first gateway release with the
  `configure_app` hook and `register_open_path`.
