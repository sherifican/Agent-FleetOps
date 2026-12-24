"""Pure readers for health status in the Fleet fleet."""
from fleet_tui.paths import resolve

from fleet_tui.models import HealthSnapshot, LoadedModel
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import Rows, amount, load_json
import glob
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request

# No service is probed until FLEET_TUI_SERVICES names some (a JSON list of systemd --user units).
# A built-in name would read as DOWN on every machine that does not run that service.
DEFAULT_SERVICES = []
BIG_MODEL_BYTES = 15_000_000_000
RELIABILITY_PATH = resolve("reliability_file")
DISK_PATH = resolve("disk_path")   # the configured model/log partition

# The UI refreshes ~every 3s, but `fleet-doctor --json` spawns nvidia-smi + systemctl + subprocess probes;
# hammering that every 3s is wasteful and can aggravate a busy GPU. Cache the heavy probes. (2026-07-02)
FLEET_DOCTOR_TTL = 30.0   # seconds
OLLAMA_PS_TTL = 5.0
GPU_TTL = 2.0             # nvidia-smi VRAM+temp+util — live-ish for the 1s refresh, still nvtop-level
SENSORS_TTL = 2.0         # hwmon temp FILE reads (cheap) — refresh ~every 2s
SERVICES_TTL = 4.0        # systemctl is-active (subprocess) — don't spawn it every 1s tick
_cache = {}               # key -> (timestamp, value); cleared by tests via _cache.clear()


def _cached(key, ttl, fn):
    """Return fn()'s value, memoized for `ttl` seconds. fn must be safe (never raise)."""
    now = time.time()
    hit = _cache.get(key)
    if hit is not None and (now - hit[0]) < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (now, val)
    return val


def read_meminfo() -> dict:
    """Parse /proc/meminfo for RAM and swap usage. Cached ~4s.
    
    Returns exactly these keys, all floats except the percents which are ints:
        ram_used_gb     GiB currently in use
        ram_total_gb    GiB installed
        ram_pct         int 0..100, percent of RAM in use
        swap_used_gb    GiB of swap in use
        swap_total_gb   GiB of swap configured
        swap_pct        int 0..100, percent of swap in use
    
    Rules:
      - Parse the MemTotal:, MemAvailable:, SwapTotal: and SwapFree: lines. Values are in kB.
      - Used RAM is MemTotal - MemAvailable, NOT MemTotal - MemFree.
      - Convert kB to GiB by dividing by 1048576.
      - swap_pct is 0 when SwapTotal is 0 (a box with no swap is not at 0% pressure by accident — it just
        has none). Guard the divide.
      - Missing keys, unreadable file, or garbage values must yield the all-zero default, never an exception.
    """
    def _do():
        try:
            meminfo = {}
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    if line.startswith(("MemTotal:", "MemAvailable:", "SwapTotal:", "SwapFree:")):
                        key, value = line.split(":", 1)
                        meminfo[key] = int(value.strip().split()[0])  # kB value
            
            # Calculate RAM values
            ram_total_kb = meminfo.get("MemTotal", 0)
            ram_available_kb = meminfo.get("MemAvailable", 0)
            ram_used_kb = ram_total_kb - ram_available_kb if ram_total_kb > 0 else 0
            
            ram_total_gb = ram_total_kb / 1048576.0
            ram_used_gb = ram_used_kb / 1048576.0
            ram_pct = int((ram_used_kb / ram_total_kb) * 100) if ram_total_kb > 0 else 0
            
            # Calculate swap values
            swap_total_kb = meminfo.get("SwapTotal", 0)
            swap_free_kb = meminfo.get("SwapFree", 0)
            swap_used_kb = swap_total_kb - swap_free_kb if swap_total_kb > 0 else 0
            
            swap_total_gb = swap_total_kb / 1048576.0
            swap_used_gb = swap_used_kb / 1048576.0
            swap_pct = int((swap_used_kb / swap_total_kb) * 100) if swap_total_kb > 0 else 0
            
            return {
                "ram_used_gb": ram_used_gb,
                "ram_total_gb": ram_total_gb,
                "ram_pct": ram_pct,
                "swap_used_gb": swap_used_gb,
                "swap_total_gb": swap_total_gb,
                "swap_pct": swap_pct
            }
        except Exception:
            # Return safe default on any error
            return {
                "ram_used_gb": 0.0,
                "ram_total_gb": 0.0,
                "ram_pct": 0,
                "swap_used_gb": 0.0,
                "swap_total_gb": 0.0,
                "swap_pct": 0
            }
    
    return _cached("meminfo", 4.0, _do)


def _on_path(program) -> bool:
    """Whether PATH has anything of that name. The system says "not found" also of a script whose interpreter is missing, and
    "permission denied" also if only a folder of PATH may not be searched."""
    return any(os.path.lexists(os.path.join(folder, program)) for folder in os.get_exec_path())


class NoDoctor(dict):
    """The empty dict read_fleet_doctor() returns if there is no fleet-doctor on PATH: nothing was asked, so nothing failed."""


def read_fleet_doctor() -> dict:
    """Read fleet-doctor output as JSON, return empty dict on any error. Cached ~30s (heavy probe).
    An answer always has a list of capabilities, so {} is no healthy answer: build_snapshot marks it as unread, and an empty
    NoDoctor as not installed."""
    def _do():
        try:
            result = subprocess.run(
                ["fleet-doctor", "--json"],
                capture_output=True,
                text=True,
                timeout=30
            )
            answer = json.loads(result.stdout)
            return answer if isinstance(answer, dict) else {}
        except FileNotFoundError:
            return {} if _on_path("fleet-doctor") else NoDoctor()
        except Exception:
            return {}
    return _cached("fleet_doctor", FLEET_DOCTOR_TTL, _do)


# What HEALTH, `fleet status` and `fleet context` say if `unread` of read_ollama_ps() is set. MODELS says it of the loaded models in
# these words too, and of those on disk in its own.
OLLAMA_UNREAD = "ollama did not answer: its loaded models are not known"


def read_ollama_ps() -> list:
    """Read ollama ps output as JSON. Never raises: an empty Rows with `unread` set if ollama does not answer with a list of
    models, so that nobody takes it for one that has none loaded. Cached ~5s."""
    def _do():
        try:
            response = urllib.request.urlopen("http://localhost:11434/api/ps", timeout=5)
            data = load_json(response.read().decode())
            if isinstance(data["models"], list):
                return data["models"]
        except Exception:
            pass
        return Rows(unread=1)
    return _cached("ollama_ps", OLLAMA_PS_TTL, _do)


def is_model(row) -> bool:
    """Whether a row of ollama's /api/ps or /api/tags names a model. One without a name cannot be shown as a model, nor stopped."""
    return isinstance(row, dict) and isinstance(row.get("name"), str) and bool(row["name"].strip())


def configured_services() -> list:
    """The unit names FLEET_TUI_SERVICES lists; none when it is unset, empty or malformed. The one
    parser of that variable: whatever depends on a service being set up asks here."""
    try:
        configured = json.loads(os.environ.get("FLEET_TUI_SERVICES", "null") or "[]")
    except (TypeError, ValueError):
        configured = None
    return (configured if isinstance(configured, list)
            and all(isinstance(n, str) and n.strip() for n in configured)
            else DEFAULT_SERVICES)


def read_services(names=None) -> dict:
    """Read systemctl status for given service names, return dict of name->active bool. Cached ~4s so the
    1s refresh doesn't spawn systemctl every tick."""
    if names is None:
        names = configured_services()

    def _do():
        result = {}
        for name in names:
            try:
                process = subprocess.run(
                    ["systemctl", "--user", "is-active", name],
                    capture_output=True,
                    text=True,
                    timeout=5
                )
                result[name] = process.stdout.strip() == "active"
            except Exception:
                result[name] = False
        return result
    return _cached("services:" + ",".join(names), SERVICES_TTL, _do)


_CARD = ("used", "total", "temp", "util")   # the first values of the query, in its order
_CARD_LOST = re.compile("device handle for gpu|gpu is lost", re.I)   # what stands in the place of the row of a card that is gone


def card_value(text):
    """A value of a row as a number; None for `[N/A]`, `[GPU is lost]`, `ERR!` and whatever else is no whole number."""
    return int(text) if re.fullmatch("-?[0-9]{1,9}", text) else None


def gpu_cards(text: str, status: int = 0) -> Rows:
    """PURE: what nvidia-smi printed, one dict per card with the keys of _CARD; None is a value that was not read. The place in the
    list is the number of the card: the one that its row names, or else its place among the rows. A card whose row is an error
    message, has fewer than three values or is not there although one with a higher number is, has nothing but None. A line with
    neither a number nor a value takes the first free place, as it can be the card that is missing between those with a number.
    `unread` is set if there may be more cards: none is listed, nvidia-smi ended with an error, or a line is no row. `unsure` is set
    if a card may stand under the number of another: two rows name the same one, or a row with a value names none."""
    rows, unread, unsure = [], status != 0, False
    for line in filter(str.strip, text.splitlines()):
        found = [value.strip() for value in line.split(",")]
        number = None
        if any(card_value(value) is not None or value.startswith("[") or value in ("N/A", "ERR!") for value in found):
            if len(found) > 4 and (card_value(found[4]) or 0) in range(64):
                number = card_value(found[4])
            if len(found) < 3:   # which of them are missing cannot be told
                found = []
        elif _CARD_LOST.search(line):
            found = []
        else:
            unread = True
            continue
        rows.append((number, dict(zip(_CARD, [card_value(value) for value in found[:4]] + [None] * 4))))
    cards, place = {}, -1
    for number, card in rows:   # these first: the place of the others is then what is left
        if number is not None:
            cards.setdefault(number, card)
    for number, card in rows:
        if cards.get(number) is card:
            place = number
            continue
        if number is None and not any(value is not None for value in card.values()):
            cards[next(free for free in range(len(cards) + 1) if free not in cards)] = card
            continue
        unsure = True
        place += 1
        while place in cards:
            place += 1
        cards[place] = card
    listed = Rows([cards.get(number) or dict.fromkeys(_CARD) for number in range(max(cards, default=-1) + 1)],
                  unread=int(unread or not cards))
    listed.unsure = unsure
    return listed


def cards_unread(gpu) -> str:
    """What is wrong with the list of read_gpu() as a whole; "" if nothing is."""
    if getattr(gpu, "unread", 0):
        return "perhaps not every card is listed" if gpu else "could not be read"
    return "two cards have the same number, or one has none" if getattr(gpu, "unsure", False) else ""


def gpu_gaps(gpu) -> list:
    """Where the heat alerts cannot be relied on: the numbers of the cards of which it is not known how hot they are, and None if
    cards_unread() has something to say. [] on a machine without nvidia-smi, which has no such card to ask for."""
    return [n for n, card in enumerate(gpu or []) if card.get("temp", 0) is None] + [None] * bool(cards_unread(gpu))


def read_gpu() -> list:
    """Per-card VRAM, temp and load via nvidia-smi, as gpu_cards() gives them. Cached ~2s. Never raises: [] without an
    nvidia-smi on PATH, and an empty Rows with `unread` set if it is there and gives no answer."""
    def _do():
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu,index",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=8)
            return gpu_cards(r.stdout, r.returncode)
        except (FileNotFoundError, PermissionError):
            return Rows(unread=1) if _on_path("nvidia-smi") else []
        except Exception:
            return Rows(unread=1)
    return _cached("gpu", GPU_TTL, _do)


def read_sensors() -> dict:
    """CPU (k10temp Tctl) + SSD (nvme Composite) temps from /sys/class/hwmon (no lm-sensors / sudo needed).
    Cached ~15s. Safe: returns {"cpu_temp":0,"ssd_temp":0} on any error (0 = unknown)."""
    def _do():
        out = {"cpu_temp": 0, "ssd_temp": 0, "ssd_ext_temp": 0}
        # external USB-NVMe SSD temp — written by the root cron (/etc/cron.d/fleet-ssd-temp); read sudo-free
        try:
            temp_path = resolve("external_ssd_temp")
            if temp_path is not None:
                with open(temp_path, opener=regular) as f:
                    out["ssd_ext_temp"] = int(f.read().strip())
        except Exception:
            out["ssd_ext_temp"] = 0
        try:
            for h in glob.glob("/sys/class/hwmon/hwmon*"):
                try:
                    name = open(os.path.join(h, "name")).read().strip()
                except Exception:
                    continue
                if name not in ("k10temp", "coretemp", "nvme"):
                    continue
                for tf in glob.glob(os.path.join(h, "temp*_input")):
                    try:
                        label = ""
                        lf = tf[:-len("_input")] + "_label"
                        if os.path.exists(lf):
                            label = open(lf).read().strip()
                        val = int(open(tf).read().strip()) // 1000
                    except Exception:
                        continue
                    if name in ("k10temp", "coretemp") and label in ("Tctl", "Package id 0") and not out["cpu_temp"]:
                        out["cpu_temp"] = val
                    elif name == "nvme" and label == "Composite" and not out["ssd_temp"]:
                        out["ssd_temp"] = val
            return out
        except Exception:
            return out
    return _cached("sensors", SENSORS_TTL, _do)


_GPU_ERROR = re.compile("xid|gpu has fallen", re.I | re.A)


def _gpu_error(line: str) -> str:
    """At most 48 characters of a line that _GPU_ERROR matches, and always the match: what follows KERR, or, if the match
    stands before it, the line with both. Never empty."""
    rest = line.split("KERR", 1)[-1].strip()
    whole = not _GPU_ERROR.search(rest)
    text = line.strip() if whole else rest
    match = _GPU_ERROR.search(text)
    if match.end() <= 48 and not (whole and "KERR" not in text[:48]):
        return text[:48]
    if not whole:
        return text[match.start():][:48]
    return text[0 if match.end() <= 42 else match.start():][:42] + "… KERR"


def read_stability() -> dict:
    """System uptime + last GPU Xid error (from the gpu_forensics log), "" if that log is there and could not be read.
    Cached ~15s. Safe: defaults on error."""
    def _do():
        out = {"uptime": "", "xid": "none"}
        try:
            secs = int(float(open("/proc/uptime").read().split()[0]))
            d, rem = divmod(secs, 86400)
            h = rem // 3600
            out["uptime"] = f"{d}d {h}h" if d else f"{h}h"
        except Exception:
            pass
        try:
            log = resolve("gpu_forensics_log")
            if log is not None:
                with open(log, errors="replace", opener=regular) as f:
                    hits = [ln for ln in f.read().splitlines() if _GPU_ERROR.search(ln)]
                out["xid"] = _gpu_error(hits[-1]) if hits else "none"
        except (FileNotFoundError, NotADirectoryError):   # there is no log; os.path.exists() also denies one in a closed folder
            pass
        except Exception:
            out["xid"] = ""
        return out
    return _cached("stability", 15.0, _do)


def read_reliability_tail(path=RELIABILITY_PATH, n=6) -> str:
    """Compact reliability signal from FLEET_HEALTH_latest.txt — the EVENT counts (tool-errors, 402
    credit/rate-limit failures, loop-breaker), which are far higher-signal than the tiny per-window
    tool success-rate (which reads 100% off a single call). Empty string if unreadable."""
    if path is None:
        return ""
    try:
        with open(path, errors="replace", opener=regular) as f:
            text = f.read()

        def grab(label):
            m = re.search(re.escape(label) + r"\s+(\d+)", text)
            return int(m.group(1)) if m else None

        errs, c402 = grab("tool returned error"), grab("API/CREDIT failures (402)")
        lb, arg = grab("loop-breaker warns/blocks"), grab("arg-repairs / unrepairable")
        parts = []
        if c402:
            parts.append(f"{c402}×402")            # cloud credit / rate-limit (often the Kimi usage cap)
        if errs is not None:
            parts.append(f"{errs} tool-err")
        if lb:
            parts.append(f"⚠{lb} loop-break")
        if arg is not None:
            parts.append(f"{arg} arg-repair")
        return " · ".join(parts)
    except Exception:
        return ""


def read_disk(path: str = DISK_PATH) -> dict:
    """Free/total GB on the model+log partition. Cached 30s; safe {} default on error."""
    if path is None:
        return {}
    def _do():
        try:
            u = shutil.disk_usage(path)
            return {"free_gb": round(u.free / 1e9, 1), "total_gb": round(u.total / 1e9, 1)}
        except Exception:
            return {}
    return _cached(f"disk:{path}", 30.0, _do)


_cpu_prev = {"total": 0, "idle": 0}   # last /proc/stat sample, for the busy% delta


def read_cpu_util() -> int:
    """CPU busy % since the LAST call, from /proc/stat (aggregate 'cpu' line) — dependency-free, no
    subprocess (just reads a proc file), matching the GPU util % display. Returns None until it has two
    samples to diff, and on any error (0 = idle is a real value, so None = unknown). Safe: never raises."""
    try:
        with open("/proc/stat") as f:
            first = f.readline()
        if not first.startswith("cpu "):
            return None
        parts = [int(x) for x in first.split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)   # idle + iowait
        total = sum(parts)
        pt, pi = _cpu_prev["total"], _cpu_prev["idle"]
        _cpu_prev["total"], _cpu_prev["idle"] = total, idle
        dt, di = total - pt, idle - pi
        if pt == 0 or dt <= 0:
            return None                       # first sample (or no elapsed jiffies) → unknown this tick
        return max(0, min(100, round(100.0 * (dt - di) / dt)))
    except Exception:
        return None


def build_snapshot(doctor: dict, ps: list, services: dict, reliability_tail: str = "", gpu: list = None,
                   sensors: dict = None, stability: dict = None, disk: dict = None,
                   cpu_util: int = None, sidecars: list = None, meminfo: dict = None) -> HealthSnapshot:
    """Compose a HealthSnapshot from parsed data. `sidecars` = llama-server sidecar records
    (modelstate.read_sidecars) — they're loaded local models too, so HEALTH's `loaded:` must
    count them. Without this, HEALTH shows 'loaded: none' while a resident sidecar (gemma4-vision
    :8336 / GLM :8090) is holding VRAM — the HEALTH↔MODELS discrepancy the owner spotted.
    A row of `ps` that names no model is left out, and `loaded_unusable` counts it. `loaded_unread` is set if `unread` of `ps` is,
    as read_ollama_ps() sets it."""
    loaded_unread = bool(getattr(ps, "unread", 0))
    ps, rows = [m for m in ps if is_model(m)], len(ps)
    loaded_unusable = rows - len(ps)
    loaded = [LoadedModel(name=m["name"], gb=round(amount(m.get("size")) / 1e9, 1)) for m in ps]
    for sc in (sidecars or []):
        loaded.append(LoadedModel(name=f"{sc.get('name','?')} (:{sc.get('port','?')})", gb=sc.get("gb", 0.0)))

    big = sum(1 for m in ps if amount(m.get("size")) > BIG_MODEL_BYTES)
    vram_note = f"{big} model(s) span both cards" if big else ""

    no_doctor = isinstance(doctor, NoDoctor)
    capabilities = doctor.get("capabilities")
    listed = capabilities if isinstance(capabilities, list) else []

    def has(c, key):
        return isinstance(c, dict) and isinstance(c.get(key), str) and bool(c[key].strip())

    critical_caps = [
        {"cap": c["capability"] if has(c, "capability") else "(no usable name)",
         "ok": c.get("available") if isinstance(c.get("available"), bool) else None,
         "detail": c.get("detail", "")}
        for c in listed
        if isinstance(c, dict) and c.get("kind") == "CRITICAL"
    ]

    sensors = sensors or {}
    meminfo = meminfo or {}
    
    return HealthSnapshot(
        services=services,
        loaded=loaded,
        vram_note=vram_note,
        critical_caps=critical_caps,
        reliability_tail=reliability_tail,
        gpu=[] if gpu is None else gpu,   # an empty one can say that it was not read
        cpu_temp=sensors.get("cpu_temp", 0),
        cpu_util=cpu_util,
        ssd_temp=sensors.get("ssd_temp", 0),
        ssd_ext_temp=sensors.get("ssd_ext_temp", 0),
        uptime=(stability or {}).get("uptime", ""),
        xid=(stability or {}).get("xid", "none"),
        disk_free_gb=(disk or {}).get("free_gb", 0.0),
        disk_total_gb=(disk or {}).get("total_gb", 0.0),
        ram_used_gb=meminfo.get("ram_used_gb", 0.0),
        ram_total_gb=meminfo.get("ram_total_gb", 0.0),
        ram_pct=meminfo.get("ram_pct", 0),
        swap_used_gb=meminfo.get("swap_used_gb", 0.0),
        swap_total_gb=meminfo.get("swap_total_gb", 0.0),
        swap_pct=meminfo.get("swap_pct", 0),
        caps_unread=not no_doctor and (not isinstance(capabilities, list)
                                       or not all(has(c, "capability") and has(c, "kind") for c in listed)),
        no_doctor=no_doctor,
        loaded_unusable=loaded_unusable,
        loaded_unread=loaded_unread,
    )


def snapshot() -> HealthSnapshot:
    """Convenience function to get a complete health snapshot."""
    from fleet_tui.sources import modelstate   # local import: sidecars for the loaded list
    return build_snapshot(
        read_fleet_doctor(),
        read_ollama_ps(),
        read_services(),
        read_reliability_tail(),
        read_gpu(),
        read_sensors(),
        read_stability(),
        read_disk(),
        read_cpu_util(),
        sidecars=modelstate.read_sidecars(),
        meminfo=read_meminfo()
    )
