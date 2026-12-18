"""The cell's network PTZ camera, for the panel's Camera tab.

The panel keeps the camera's login on this computer, as it keeps the gateway
key: the browser only ever talks to the panel. The camera is a Uniview-style
IP camera (LAPI over HTTP digest), such as the Hiseeu PTZ on the FR20 cell.

What it offers the panel:

- the live picture, as single JPEG frames the page pulls one after another
  (the camera's own snapshot, 640x360), or an HD picture from the camera's
  video stream through ffmpeg when ffmpeg is installed;
- pan, tilt and zoom while a button is held: each move is a short lease the
  page renews, so a closed tab or a lost network can't leave it turning;
- the pan/tilt position, a Home view, and going to it;
- the camera's microphone as an MP3 stream through ffmpeg (when the camera
  file says "audio": true);
- the camera's own video-stream and picture settings, as on the portal's
  Cameras tab.

The camera is configured from a small JSON file (`fws-panel serve
--camera-file`), so nothing about it lives in the repository:

    {"name": "FR20 camera", "address": "10.10.10.244", "username": "admin",
     "password_file": "/etc/fws-panel/camera-password",
     "home": {"pan": 222, "tilt": 0}, "audio": true}
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("fws_panel.camera")

# Uniview PTZ command codes (LAPI PTZCtrl).
PTZ = {
    "stop": 0x0901,
    "up": 0x0402,
    "down": 0x0404,
    "left": 0x0504,
    "right": 0x0502,
    "up-left": 0x0702,
    "down-left": 0x0704,
    "up-right": 0x0802,
    "down-right": 0x0804,
    "zoom-in": 0x0302,
    "zoom-out": 0x0304,
}
MOVES = tuple(k for k in PTZ if k != "stop")

#: A move stops by itself this long after its last renewal.
MOVE_LEASE_S = 0.8
#: A snapshot is shared by everyone watching for this long.
FRAME_TTL_S = 0.2
#: The HD picture's ffmpeg stops this long after the last viewer.
HD_IDLE_S = 10.0
HD_WIDTH = 1280
HD_FPS = 8
#: Most people listening at once; each one is an ffmpeg.
MAX_LISTENERS = 4
#: A listen ticket (for the page's <audio>, which can't send a header) lasts this long.
TICKET_S = 30.0
CODEC_NAME = {1: "h264", 2: "h265"}
CODEC_ID = {v: k for k, v in CODEC_NAME.items()}
IMAGE_KEYS = {
    "brightness": "Brightness",
    "contrast": "Contrast",
    "saturation": "Saturation",
    "sharpness": "Sharpness",
}


class CameraError(Exception):
    """The camera did not answer, refused, or the request was wrong."""


@dataclass
class CameraConfig:
    name: str
    address: str
    username: str
    password: str
    home: dict | None = None
    home_file: str | None = None
    audio: bool = False

    @classmethod
    def load(cls, path: str, state_dir: str | None = None) -> CameraConfig:
        d = json.loads(Path(path).read_text())
        addr = str(d.get("address", ""))
        ip = ipaddress.ip_address(addr)  # raises on a name or junk
        if ip.version != 4 or not ip.is_private or ip.is_loopback:
            raise ValueError(
                "camera address must be a private IPv4 address on the plant network"
            )
        pw_file = d.get("password_file")
        if not pw_file:
            raise ValueError("camera password_file is missing")
        password = Path(pw_file).read_text().strip()
        home = d.get("home")
        home_file = os.path.join(state_dir, "camera-home.json") if state_dir else None
        # A Home set from the panel overrides the one in the file.
        if home_file and os.path.exists(home_file):
            try:
                home = json.loads(Path(home_file).read_text())
            except ValueError:
                log.warning("ignoring unreadable %s", home_file)
        return cls(
            name=str(d.get("name") or "Camera")[:80],
            address=addr,
            username=str(d.get("username", "admin")),
            password=password,
            home=_check_home(home) if home is not None else None,
            home_file=home_file,
            audio=bool(d.get("audio", False)),
        )


def _check_home(h) -> dict:
    pan, tilt = float(h["pan"]), float(h["tilt"])
    if not (0 <= pan <= 360 and 0 <= tilt <= 90):
        raise ValueError("home must be pan 0..360 and tilt 0..90")
    return {"pan": pan, "tilt": tilt}


class Digest:
    """HTTP digest (MD5, qop=auth or none) to one camera, reusing its nonce."""

    def __init__(self, host: str, user: str, password: str, timeout: float = 5.0):
        self.host, self.user, self.password, self.timeout = (
            host,
            user,
            password,
            timeout,
        )
        self.challenge: dict[str, str] | None = None
        self.nc = 0

    def _auth(self, method: str, uri: str) -> str:
        c = self.challenge or {}
        md5 = lambda s: hashlib.md5(s.encode()).hexdigest()  # noqa: E731
        ha1 = md5(f"{self.user}:{c.get('realm', '')}:{self.password}")
        ha2 = md5(f"{method}:{uri}")
        qops = [q.strip() for q in c.get("qop", "").split(",")]
        parts = [
            f'username="{self.user}"',
            f'realm="{c.get("realm", "")}"',
            f'nonce="{c.get("nonce", "")}"',
            f'uri="{uri}"',
        ]
        if "auth" in qops:
            self.nc += 1
            nc = f"{self.nc:08x}"
            cnonce = secrets.token_hex(8)
            resp = md5(f"{ha1}:{c.get('nonce', '')}:{nc}:{cnonce}:auth:{ha2}")
            # In curl's order: some cameras parse the fields by position.
            parts += [
                f'cnonce="{cnonce}"',
                f"nc={nc}",
                "qop=auth",
                f'response="{resp}"',
            ]
        else:
            nonce = c.get("nonce", "")
            parts.append(f'response="{md5(f"{ha1}:{nonce}:{ha2}")}"')
        if c.get("opaque"):
            parts.append(f'opaque="{c["opaque"]}"')
        if c.get("algorithm"):
            parts.append(f"algorithm={c['algorithm']}")
        return "Digest " + ", ".join(parts)

    def request(
        self, method: str, path: str, body: dict | None = None
    ) -> tuple[int, bytes, str]:
        data = json.dumps(body).encode() if body is not None else None
        for _ in range(2):
            headers = {}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if self.challenge:
                headers["Authorization"] = self._auth(method, path)
            conn = http.client.HTTPConnection(self.host, 80, timeout=self.timeout)
            try:
                conn.request(method, path, body=data, headers=headers)
                res = conn.getresponse()
                payload = res.read()
            except OSError as e:
                raise CameraError("the camera did not answer") from e
            finally:
                conn.close()
            if res.status != 401:
                return res.status, payload, res.getheader("content-type") or ""
            h = res.getheader("www-authenticate") or ""
            if not h.lower().startswith("digest "):
                break
            self.challenge = {
                m.group(1).lower(): m.group(2) if m.group(2) is not None else m.group(3)
                for m in re.finditer(r'(\w+)=(?:"([^"]*)"|([^,\s]+))', h[7:])
            }
            self.nc = 0
        raise CameraError("the camera refused the panel's login")


class HdFeed:
    """The camera's main stream as JPEG frames, through ffmpeg, while watched."""

    def __init__(self, url: str):
        self.url = url
        self.proc: subprocess.Popen | None = None
        self.frame: bytes | None = None
        self.seq = 0
        self.last_wanted = 0.0
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)

    @staticmethod
    def available() -> bool:
        return shutil.which("ffmpeg") is not None

    def _start(self):
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "quiet",
            "-rtsp_transport",
            "tcp",
            "-i",
            self.url,
            "-an",
            "-vf",
            f"fps={HD_FPS},scale={HD_WIDTH}:-2",
            "-q:v",
            "6",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "pipe:1",
        ]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._idle, args=(self.proc,), daemon=True).start()

    def _read(self, proc: subprocess.Popen):
        buf = b""
        while True:
            chunk = proc.stdout.read(65536) if proc.stdout else b""
            if not chunk:
                break
            buf += chunk
            while True:
                start = buf.find(b"\xff\xd8")
                end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                if start < 0 or end < 0:
                    buf = buf[start:] if start >= 0 else b""
                    break
                with self.cond:
                    self.frame = buf[start : end + 2]
                    self.seq += 1
                    self.cond.notify_all()
                buf = buf[end + 2 :]
        with self.lock:
            if self.proc is proc:
                self.proc = None

    def _idle(self, proc: subprocess.Popen):
        while proc.poll() is None:
            time.sleep(1)
            if time.monotonic() - self.last_wanted > HD_IDLE_S:
                proc.terminate()
                return

    def next(self, after: int, timeout: float = 5.0) -> tuple[int, bytes] | None:
        with self.cond:
            self.last_wanted = time.monotonic()
            if self.proc is None or self.proc.poll() is not None:
                self.frame = None
                self._start()
            self.cond.wait_for(
                lambda: self.frame is not None and self.seq > after, timeout
            )
            if self.frame is None or self.seq <= after:
                return None
            return self.seq, self.frame

    def close(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()


class Camera:
    def __init__(self, conf: CameraConfig, client: Digest | None = None):
        self.conf = conf
        self.http = client or Digest(conf.address, conf.username, conf.password)
        self.lock = threading.Lock()  # one command at a time, in order
        self.stop_timer: threading.Timer | None = None
        self.stopped_holds: list[str] = []
        self.frame: tuple[float, bytes] | None = None
        self.frame_lock = threading.Lock()
        from urllib.parse import quote

        self._rtsp = (
            f"rtsp://{quote(conf.username, safe='')}:{quote(conf.password, safe='')}"
            f"@{conf.address}:554/media/video"
        )
        self.hd = HdFeed(self._rtsp + "1")
        self.listeners = 0
        self.tickets: dict[str, float] = {}

    def info(self) -> dict:
        return {
            "configured": True,
            "name": self.conf.name,
            "ptz": True,
            "home": self.conf.home is not None,
            "hd": HdFeed.available(),
            "audio": self.conf.audio and HdFeed.available(),
            "settings": True,
        }

    # -------------------------------------------------------- pictures

    def snapshot(self) -> bytes:
        with self.frame_lock:
            now = time.monotonic()
            if self.frame and now - self.frame[0] < FRAME_TTL_S:
                return self.frame[1]
            status, data, ctype = self.http.request(
                "GET", "/LAPI/V1.0/Channels/0/Media/Video/Streams/0/Snapshot"
            )
            if status != 200 or not ctype.startswith("image/jpeg"):
                raise CameraError(f"the camera sent no picture (HTTP {status})")
            self.frame = (now, data)
            return data

    # -------------------------------------------------------- pan, tilt, zoom

    def _lapi(self, path: str, method: str = "GET", body: dict | None = None):
        status, data, _ = self.http.request(
            method, f"/LAPI/V1.0/Channels/0{path}", body
        )
        try:
            r = json.loads(data).get("Response", {})
        except ValueError:
            r = {}
        if status != 200 or r.get("ResponseCode") != 0:
            raise CameraError(
                f"the camera refused: {r.get('ResponseString') or f'HTTP {status}'}"
            )
        return r.get("Data")

    def _command(self, cmd: int, speed: int):
        self._lapi(
            "/PTZ/PTZCtrl",
            "PUT",
            {
                "PTZCmd": cmd,
                "ContinueTime": 0,
                "Para1": speed,
                "Para2": speed,
                "Para3": 0,
            },
        )

    def _cancel_timer(self):
        if self.stop_timer:
            self.stop_timer.cancel()
            self.stop_timer = None

    def move(self, direction: str, speed: int, hold: str | None = None):
        if direction not in MOVES:
            raise CameraError(f"unknown move {direction!r}")
        speed = max(1, min(9, int(speed)))
        with self.lock:
            if hold and hold in self.stopped_holds:
                return
            self._cancel_timer()
            self.stop_timer = threading.Timer(MOVE_LEASE_S, self._lease_ended)
            self.stop_timer.daemon = True
            self.stop_timer.start()
            self._command(PTZ[direction], speed)

    def _lease_ended(self):
        try:
            self.stop()
        except CameraError as e:
            log.warning("camera stop after lease failed: %s", e)

    def stop(self, hold: str | None = None):
        with self.lock:
            if hold:
                self.stopped_holds.append(hold)
                del self.stopped_holds[:-64]
            self._cancel_timer()
            self._command(PTZ["stop"], 0)

    def position(self) -> dict:
        with self.lock:
            d = self._lapi("/PTZ/AbsoluteMove") or {}
        return {
            "pan": float(d.get("Longitude", 0)),
            "tilt": float(d.get("Latitude", 0)),
        }

    def go_to(self, pan: float, tilt: float):
        h = _check_home({"pan": pan, "tilt": tilt})
        with self.lock:
            self._cancel_timer()
            self._lapi(
                "/PTZ/AbsoluteMove",
                "PUT",
                {"Longitude": h["pan"], "Latitude": h["tilt"]},
            )

    def go_home(self):
        if not self.conf.home:
            raise CameraError("this camera has no Home view yet")
        self.go_to(self.conf.home["pan"], self.conf.home["tilt"])

    def set_home(self) -> dict:
        """Makes where the camera points now its Home view, and keeps it."""
        h = _check_home(self.position())
        h = {"pan": round(h["pan"], 1), "tilt": round(h["tilt"], 1)}
        if self.conf.home_file:
            tmp = self.conf.home_file + ".tmp"
            Path(tmp).write_text(json.dumps(h))
            os.replace(tmp, self.conf.home_file)
        self.conf.home = h
        return h

    # -------------------------------------------------------- sound

    def ticket(self) -> str:
        """A one-time, short-lived pass for one listen request."""
        now = time.monotonic()
        self.tickets = {t: x for t, x in self.tickets.items() if x > now}
        t = secrets.token_urlsafe(24)
        self.tickets[t] = now + TICKET_S
        return t

    def use_ticket(self, t: str | None) -> bool:
        exp = self.tickets.pop(t or "", 0.0)
        return exp > time.monotonic()

    def listen(self):
        """The microphone (from the light sub stream) as MP3 chunks, one ffmpeg
        per listener. Quiet rooms are lifted by a level normaliser."""
        if not (self.conf.audio and HdFeed.available()):
            raise CameraError("this camera's sound is off")
        if self.listeners >= MAX_LISTENERS:
            raise CameraError("too many people are listening")
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "quiet", "-rtsp_transport", "tcp",
            "-i", self._rtsp + "2", "-vn",
            "-af", "highpass=f=120,dynaudnorm=f=100:g=5:m=20",
            "-ac", "1", "-ar", "22050", "-c:a", "libmp3lame", "-b:a", "48k",
            "-flush_packets", "1", "-f", "mp3", "pipe:1",
        ]  # fmt: skip
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.listeners += 1

        def chunks():
            try:
                while True:
                    b = proc.stdout.read(4096) if proc.stdout else b""
                    if not b:
                        return
                    yield b
            finally:
                proc.terminate()
                self.listeners -= 1

        return chunks()

    # -------------------------------------------------------- settings

    def settings(self) -> dict:
        """The main stream's encoding and the picture, with the camera's limits."""
        with self.lock:
            streams = self._lapi("/Media/Video/Streams/DetailInfos") or {}
            caps = self._lapi("/Media/Video/Capabilities") or {}
            enh = self._lapi("/Image/Enhance") or {}
        main = next(
            (v.get("VideoEncodeInfo") for v in streams.get("VideoStreamInfos", [])
             if v.get("ID") == 0),
            None,
        )  # fmt: skip
        cap0 = next(
            (c for c in caps.get("StreamCapabilityList", []) if c.get("ID") == 0), None
        )
        if not main or not cap0:
            raise CameraError("the camera did not describe its main stream")
        res = lambda r: f"{r['Width']}x{r['Height']}"  # noqa: E731
        rl = cap0.get("ResolutionCapabilityList", [])
        return {
            "video": {
                "resolution": res(main["Resolution"]),
                "fps": main["FrameRate"],
                "bitrate": main["BitRate"],
                "codec": CODEC_NAME.get(main.get("EncodeFormat"), "h265"),
            },
            "options": {
                "resolutions": [res(r) for r in rl],
                "max_fps": cap0.get("MaxFrameRate", 30),
                "min_bitrate": min((r["MinBitRate"] for r in rl), default=128),
                "max_bitrate": max((r["MaxBitRate"] for r in rl), default=16384),
                "codecs": [
                    CODEC_NAME[f] for f in caps.get("EncodeFormatList", [])
                    if f in CODEC_NAME
                ],
            },
            "image": {k: enh.get(v) for k, v in IMAGE_KEYS.items()},
        }  # fmt: skip

    def update_settings(self, patch: dict) -> dict:
        """Changes only the fields given, checked against the camera's limits."""
        if not isinstance(patch, dict) or set(patch) - {"video", "image"}:
            raise ValueError("send video and/or image")
        now = self.settings()
        opt = now["options"]
        v = patch.get("video") or {}
        im = patch.get("image") or {}
        if not isinstance(v, dict) or not isinstance(im, dict):
            raise ValueError("video and image must be objects")
        if set(v) - {"resolution", "fps", "bitrate", "codec"}:
            raise ValueError("video takes resolution, fps, bitrate and codec")
        if set(im) - set(IMAGE_KEYS):
            raise ValueError("image takes brightness, contrast, saturation, sharpness")
        if "resolution" in v and v["resolution"] not in opt["resolutions"]:
            raise ValueError(f"the camera can't do {v['resolution']}")
        if "fps" in v and not (
            isinstance(v["fps"], int) and 1 <= v["fps"] <= opt["max_fps"]
        ):
            raise ValueError(f"frame rate must be 1 to {opt['max_fps']}")
        if "bitrate" in v and not (
            isinstance(v["bitrate"], int)
            and opt["min_bitrate"] <= v["bitrate"] <= opt["max_bitrate"]
        ):
            raise ValueError(
                f"bitrate must be {opt['min_bitrate']} to {opt['max_bitrate']} kbit/s"
            )
        if "codec" in v and v["codec"] not in opt["codecs"]:
            raise ValueError(f"the camera can't encode {v['codec']}")
        for k, x in im.items():
            if not (isinstance(x, int) and 0 <= x <= 255):
                raise ValueError(f"{k} must be 0 to 255")
        with self.lock:
            if v:
                streams = self._lapi("/Media/Video/Streams/DetailInfos")
                main = next(s for s in streams["VideoStreamInfos"] if s["ID"] == 0)[
                    "VideoEncodeInfo"
                ]
                if "resolution" in v:
                    w, h = (int(n) for n in v["resolution"].split("x"))
                    main["Resolution"] = {"Width": w, "Height": h}
                if "fps" in v:
                    main["FrameRate"] = v["fps"]
                if "bitrate" in v:
                    main["BitRate"] = v["bitrate"]
                if "codec" in v:
                    main["EncodeFormat"] = CODEC_ID[v["codec"]]
                self._lapi("/Media/Video/Streams/DetailInfos", "PUT", streams)
            if im:
                enh = self._lapi("/Image/Enhance")
                for k, x in im.items():
                    enh[IMAGE_KEYS[k]] = x
                self._lapi("/Image/Enhance", "PUT", enh)
        return self.settings()

    def close(self):
        self._cancel_timer()
        self.hd.close()
