"""D-Star, DMR and P25 to each other through the mbelib-neo plugin, groups mbelib-direct
(Transcode = direct: the outgoing frame made from the incoming one's vocoder parameters)
and mbelib-audio (Transcode = audio: decoded and encoded again). tcd-a has all three on
the plugin (overlay/mbelib-direct, overlay/mbelib-audio); the test reads which of the two
from the monitor and checks that the target's frames come from that path.
Results: /e2e/out/results/mbelib-<direct|audio>/<test>.json (+ .wav).
"""
import json
import os
import time
import urllib.request

import numpy as np
import pytest

import audio
from clients.dmr import MMDVMClient
from clients.dstar import DExtraClient
from clients.p25 import P25Client

pytestmark = pytest.mark.needs_ambe

A = os.environ.get("URFD_A", "172.30.0.10")
MONITOR = f"http://{A}:8080/api/"
PLUGIN = "mbelib-neo"
# one transcoding between two codecs (the suite's "cross"), on en_male 6 s: the lowest path
# measured 2.39 (audio, dstar_to_p25), minus the room the floor had before
FLOOR = 2.07


def api(path, body=None):
    req = urllib.request.Request(MONITOR + path, data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode() or "{}")


def direct():
    return api("stats")["config"]["transcode_direct"]


def plugin_row(codec):
    """the plugin's row for codec (dstar, dmr, p25): decodes, encodes, transcodes"""
    rows = [x for x in api("stats")["swvocoders"] if x["codec"] == codec and x["name"] == PLUGIN]
    assert rows, f"no {PLUGIN} row for {codec}"
    return {k: sum(x.get(k, 0) for x in rows) for k in ("decodes", "encodes", "transcodes")}


MAKE = {
    "dmr": lambda: MMDVMClient(A, dmrid=1234004, callsign="DL1DDD", password="secret", module="A", tg=9001),
    "dstar": lambda: DExtraClient(A, callsign="DL1AAA", module="A"),
    "p25": lambda: P25Client(A, callsign="DL1GGG", src_id=1234007),
}


def connect(c):
    if isinstance(c, MMDVMClient):
        assert c.login() == "ok"
        c.link(wait=0.05)
    else:
        c.connect()
    return c


def transfer(src, dst, ref):
    tx, rx = connect(MAKE[src]()), connect(MAKE[dst]())
    try:
        time.sleep(1.0)
        rx.start_capture()
        tx.send_pcm(ref)
        rx.wait_quiet(1.0, timeout=15)
        return rx.stop_capture()
    finally:
        for c in (tx, rx):
            try:
                c.disconnect()
            except Exception:
                pass
        time.sleep(2.0)   # the stream's states free again


def test_choices():
    s = api("stats")
    for codec in ("dstar", "dmr", "p25"):
        assert s["codecs"][codec]["use"] == PLUGIN, s["codecs"]
    assert s["transcode_available"], s


@pytest.mark.parametrize("src,dst", [("dstar", "dmr"), ("dmr", "dstar"), ("dstar", "p25"),
                                     ("p25", "dstar"), ("dmr", "p25"), ("p25", "dmr")])
def test_path(src, dst):
    mode = "direct" if direct() else "audio"
    ref = audio.load_fixture("en_male")
    ref = ref[: int(6.0 * audio.FS) // 320 * 320]
    before = plugin_row(dst)
    cap = transfer(src, dst, ref)
    after = plugin_row(dst)
    coded = {k: after[k] - before[k] for k in after}
    deg = cap.pcm() if cap.streams else np.zeros(0, dtype=np.int16)
    name = f"{src}_to_{dst}"
    q = audio.quality(ref, deg, f"{mode} {name}")
    res = f"/e2e/out/results/mbelib-{mode}"
    os.makedirs(res, exist_ok=True)
    with open(os.path.join(res, name + ".json"), "w") as f:
        json.dump({"test": name, "mode": mode, "quality": q, "target_codec": coded}, f, indent=1, default=str)
    if len(deg):
        audio.save_wav(os.path.join(res, name + ".wav"), deg)
    print(f"\n[{mode} {name}] {json.dumps(q, default=str)} {coded}")
    assert q.get("ok") and q["coverage"] > 0.9, q
    assert q["pesq"] is not None and q["pesq"] >= FLOOR, q
    # 6 s are 300 frames
    if mode == "direct":
        assert coded["transcodes"] >= 200 and coded["encodes"] < 10, coded
    else:
        assert coded["encodes"] >= 200 and coded["transcodes"] == 0, coded
