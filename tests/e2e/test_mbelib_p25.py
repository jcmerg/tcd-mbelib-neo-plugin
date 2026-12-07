"""P25 through the mbelib-neo plugin (CodecP25 = mbelib-neo) or tcd's own OP25 vocoder.

P25_CONFIG names tcd-a's configuration:
  plugin  CodecP25 = mbelib-neo (group mbelib-p25, overlay/mbelib-p25; the default)
  old     the plugin of 1.0.2 (no P25) next to op25 and codec2: only op25 is offered
          (group mbelib-old, run_old.sh)
P25_INI is the stack's tcd-a/tcd.ini as the runner sees it; without it the test finds it
from urfd-a's network (out/stacks/<stack>/net of the stack started last on it).
Results: /e2e/out/results/mbelib-p25/ (plugin), /e2e/out/results/mbelib-old/ (old),
<test>.json (+ .wav).

P25 always arrives on module A ([P25] AutoLinkModule); C is another transcoded module.
"""
import glob
import json
import os
import threading
import time
import urllib.request

import numpy as np
import pytest

import audio
from clients.dmr import MMDVMClient
from clients.dstar import DExtraClient
from clients.m17 import M17Client
from clients.p25 import P25Client

# every path has D-Star or DMR on the plugin
pytestmark = pytest.mark.needs_ambe

A = os.environ.get("URFD_A", "172.30.0.10")
CONFIG = os.environ.get("P25_CONFIG", "plugin")
MONITOR = f"http://{A}:8080"
RES = "/e2e/out/results/" + {"plugin": "mbelib-p25", "old": "mbelib-old"}[CONFIG]
PLUGIN = "mbelib-neo"
ON_PLUGIN = CONFIG == "plugin"


def find_ini():
    """the stack's tcd-a/tcd.ini: P25_INI, else the stack whose network urfd-a is on (the
    one started last: a stack stopped before may have left the same network behind)"""
    if os.environ.get("P25_INI"):
        return os.environ["P25_INI"]
    net = A.rsplit(".", 1)[0]
    nets = [f for f in glob.glob("/e2e/out/stacks/*/net") if open(f).read().strip() == net]
    if not nets:
        return ""
    return os.path.join(os.path.dirname(max(nets, key=os.path.getmtime)), "config/tcd-a/tcd.ini")


INI = find_ini()

# PESQ floors per path on en_male, 6 s: the lowest of the groups mbelib-p25 (through the
# plugin) and mbelib-old (OP25), with either codec plugin leading (p25_to_dmr 2.72,
# p25_to_dstar 2.47, p25_to_m17 2.70, dmr_to_p25 2.47, dstar_to_p25 2.33, m17_to_p25 2.58),
# minus the room the floors had before
FLOOR = {"p25_to_dmr": 2.31, "p25_to_dstar": 2.01, "p25_to_m17": 2.34,
         "dmr_to_p25": 2.15, "dstar_to_p25": 1.97, "m17_to_p25": 2.16}
# P25 -> DMR level with OP25, dB of the received against the fixture (-14.1 measured)
LEVEL_P25_TO_DMR = -14.3


def ref_pcm(seconds=6.0, name="en_male"):
    p = audio.load_fixture(name)
    return p[: int(seconds * audio.FS) // 320 * 320]


def record(test, ref, cap):
    os.makedirs(RES, exist_ok=True)
    deg = cap.pcm() if cap.streams else np.zeros(0, dtype=np.int16)
    q = audio.quality(ref, deg, f"{CONFIG} {test}")
    with open(os.path.join(RES, test + ".json"), "w") as f:
        json.dump({"test": test, "config": CONFIG, "quality": q}, f, indent=1, default=str)
    if len(deg):
        audio.save_wav(os.path.join(RES, test + ".wav"), deg)
    print(f"\n[{CONFIG} {test}] {json.dumps(q, default=str)}")
    return q


def assert_audio(q, floor):
    assert q.get("ok"), q
    assert q["coverage"] > 0.9, q
    assert q["pesq"] is not None and q["pesq"] >= floor, q


def monitor(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(MONITOR + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def p25_stats():
    """the plugin's P25 entry of /api/stats, None without one (old: no P25 in the plugin)"""
    _, s = monitor("/api/stats")
    return next((sw for sw in s.get("swvocoders", []) if sw.get("codec") == "p25" and not sw.get("builtin")
                 and sw.get("name") == PLUGIN), None)


def builtin_stats(codec):
    """the entry of tcd's own vocoder for codec ("p25": OP25, "m17": Codec2) in /api/stats"""
    _, s = monitor("/api/stats")
    return next((sw for sw in s.get("swvocoders", []) if sw.get("codec") == codec and sw.get("builtin")), None)


def m17_stats():
    """the entry of what does M17 for new streams: tcd's Codec2, or the plugin CodecM17 names"""
    _, s = monitor("/api/stats")
    use = s["codecs"]["m17"]["use"]
    return next(sw for sw in s.get("swvocoders", []) if sw.get("codec") == "m17"
                and (sw.get("builtin") if use == "codec2" else sw.get("name") == use))


@pytest.fixture
def clients():
    made = []

    def make(cls, *a, **kw):
        c = cls(*a, **kw)
        made.append(c)
        return c
    yield make
    for c in made:
        try:
            c.disconnect()
        except Exception:
            pass
    time.sleep(0.3)


def connect(c):
    if isinstance(c, MMDVMClient):
        assert c.login() == "ok"
        c.link(wait=0.05)
    else:
        c.connect()
    return c


MAKE = {
    "p25": lambda mk: mk(P25Client, A, callsign="DL1GGG", src_id=1234007),
    "dmr": lambda mk: mk(MMDVMClient, A, dmrid=1234004, callsign="DL1DDD", password="secret", module="A", tg=9001),
    "dstar": lambda mk: mk(DExtraClient, A, callsign="DL1AAA", module="A"),
    "m17": lambda mk: mk(M17Client, A, callsign="DL1HHH", module="A"),
}


def transfer(clients, src, dst, ref):
    tx, rx = connect(MAKE[src](clients)), connect(MAKE[dst](clients))
    time.sleep(1.0)
    rx.start_capture()
    tx.send_pcm(ref)
    rx.wait_quiet(1.0, timeout=15)
    return rx.stop_capture()


def test_options():
    status, s = monitor("/api/stats")
    assert status == 200
    p25 = s["codecs"]["p25"]
    if ON_PLUGIN:
        assert "op25" in p25["options"] and PLUGIN in p25["options"], p25
        assert p25["use"] == PLUGIN, p25
    else:
        assert p25["options"] == ["op25"], p25
        assert p25["use"] == "op25", p25


@pytest.mark.parametrize("src,dst", [("p25", "dmr"), ("p25", "dstar"), ("p25", "m17"),
                                     ("dmr", "p25"), ("dstar", "p25"), ("m17", "p25")])
def test_path(clients, src, dst):
    ref = ref_pcm()
    q = record(f"{src}_to_{dst}", ref, transfer(clients, src, dst, ref))
    assert_audio(q, FLOOR[f"{src}_to_{dst}"])


def test_codec_used(clients):
    """P25 in and out go through the plugin with CodecP25 = mbelib-neo (old: the plugin
    has no P25 entry)"""
    before = p25_stats()
    if not ON_PLUGIN:
        assert before is None
    ref = ref_pcm(3)
    transfer(clients, "p25", "dmr", ref)
    time.sleep(1.0)
    transfer(clients, "dmr", "p25", ref)
    if not ON_PLUGIN:
        return
    after = p25_stats()
    # coded by the plugin: from the audio (encodes) or, where it also decoded the
    # source (Transcode = direct), from the source's frame (transcodes)
    coded = lambda s: s["encodes"] + s.get("transcodes", 0)
    dec, enc = after["decodes"] - before["decodes"], coded(after) - coded(before)
    assert dec >= 100 and enc >= 100, (before, after)
    # tcd's once-a-second stats: 2 s after the last frame the entry is idle again
    time.sleep(3.5)
    idle = p25_stats()
    assert idle["active_module"] == "" and idle["cached_streams"] == 0, idle


def test_builtin_rows(clients):
    """tcd's own vocoders are rows of the monitor's vocoder table: OP25 counts the P25
    frames when P25 is on op25 and none on the plugin; M17's frames are counted by what
    CodecM17 chose"""
    op25, c2 = builtin_stats("p25"), m17_stats()
    assert op25 and op25["name"] == "OP25", op25
    ref = ref_pcm(3)
    transfer(clients, "p25", "m17", ref)
    time.sleep(1.0)
    transfer(clients, "m17", "p25", ref)
    op25_after, c2_after = builtin_stats("p25"), m17_stats()
    dec, enc = op25_after["decodes"] - op25["decodes"], op25_after["encodes"] - op25["encodes"]
    if ON_PLUGIN:
        assert dec == 0 and enc == 0, (op25, op25_after)
    else:
        assert dec >= 100 and enc >= 100, (op25, op25_after)
    assert c2_after["decodes"] - c2["decodes"] >= 100 and c2_after["encodes"] - c2["encodes"] >= 100, (c2, c2_after)
    time.sleep(3.5)
    assert builtin_stats("p25")["active_module"] == "" and m17_stats()["active_module"] == ""


@pytest.mark.skipif(ON_PLUGIN, reason="OP25 only: the level stays what it was")
def test_level_unchanged(clients):
    ref = ref_pcm()
    q = record("level_p25_to_dmr", ref, transfer(clients, "p25", "dmr", ref))
    assert abs(q["gain_db"] - LEVEL_P25_TO_DMR) <= 0.5, q


@pytest.mark.skipif(not ON_PLUGIN, reason="P25 through the plugin on two modules")
def test_two_modules(clients):
    """P25 -> DMR on A while a D-Star stream runs on C: tcd encodes P25 for C through the
    plugin too. A must sound about as on its own (a state shared between the streams
    garbles both); the same path varies by about 0.1 from run to run, so 0.25 of room."""
    ref = ref_pcm()
    alone = audio.quality(ref, transfer(clients, "p25", "dmr", ref).pcm())
    time.sleep(1.0)
    p, d = connect(MAKE["p25"](clients)), connect(MAKE["dmr"](clients))
    c = connect(clients(DExtraClient, A, callsign="DL1CCC", module="C"))
    time.sleep(1.0)
    d.start_capture()
    other = threading.Thread(target=c.send_pcm, args=(ref_pcm(name="de_female"),))
    other.start()
    p.send_pcm(ref)
    other.join()
    d.wait_quiet(1.0, timeout=15)
    q = record("two_modules_p25_to_dmr", ref, d.stop_capture())
    assert_audio(q, FLOOR["p25_to_dmr"])
    assert q["pesq"] >= alone["pesq"] - 0.25, (q, alone)


def test_api_rejects_unknown():
    status, _ = monitor("/api/codec", {"codec": "p25", "use": "foo"})
    assert status == 400


@pytest.mark.skipif(not ON_PLUGIN, reason="switching needs two choices")
def test_switch_next_stream(clients):
    """A switch while P25 is talking: that stream stays on the plugin, the next one
    goes to OP25."""
    ref = ref_pcm()
    before = p25_stats()
    done = {}
    t = threading.Thread(target=lambda: done.setdefault("cap", transfer(clients, "p25", "dmr", ref)))
    t.start()
    time.sleep(3.0)
    try:
        status, _ = monitor("/api/codec", {"codec": "p25", "use": "op25"})
        assert status == 200
        t.join()
        mid = p25_stats()
        time.sleep(1.0)
        transfer(clients, "p25", "dmr", ref)
        after = p25_stats()
        _, s = monitor("/api/stats")
        assert s["codecs"]["p25"]["use"] == "op25"
    finally:
        monitor("/api/codec", {"codec": "p25", "use": PLUGIN})
    # the first stream: all of its frames (6 s, 300) through the plugin, also after the switch
    assert mid["decodes"] - before["decodes"] >= 280, (before, mid)
    assert after["decodes"] == mid["decodes"], (mid, after)


def test_save_writes_codecp25():
    """Saving the configuration writes CodecP25 when there is a choice (the choice of
    now, not the line that was there), else nothing."""
    assert INI and os.path.exists(INI), INI
    want = ["op25"] if ON_PLUGIN else []
    try:
        if ON_PLUGIN:
            assert monitor("/api/codec", {"codec": "p25", "use": "op25"})[0] == 200
        status, _ = monitor("/api/save", {})
        assert status == 200
        lines = [l.split("=", 1)[1].split("#")[0].strip() for l in open(INI) if l.split("=", 1)[0].strip() == "CodecP25"]
        assert lines == want, lines
    finally:
        if ON_PLUGIN:
            monitor("/api/codec", {"codec": "p25", "use": PLUGIN})
            monitor("/api/save", {})
