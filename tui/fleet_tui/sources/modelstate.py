"""Fleet-model runtime state — which models are LOADED (running, in VRAM) vs COLD on disk (idle).

Pure + headless: `build_model_states` does no I/O (unit-test target); the readers hit ollama and
safe-default to []. Loaded models come from /api/ps (with an idle-unload countdown from expires_at);
the rest of the pulled models (/api/tags) are the cold/idle set.
"""
from fleet_tui.models import ModelState, InstalledModel
from fleet_tui.sources.health import card_value, is_model
from fleet_tui.sources.receipts import Rows, amount, load_json
import datetime
import subprocess
import time
import urllib.request

OLLAMA = "http://localhost:11434"
BUSY_UTIL = 20          # GPU % above which a loaded model is treated as "in-flight"
_util_cache = {}        # tiny time-cache so we don't spawn nvidia-smi every refresh
_sidecar_vram_cache = {}  # cache for sidecar VRAM readings


# Known llama-server sidecars — (port, label). Bonsai Ternary 27B is on-demand (`bonsai-serve`), so it's
# only reachable on :8100 while running → it appears here as a LOADED model (with VRAM + in-flight) whenever
# it's up, and simply drops off the list when stopped (read_sidecars safe-skips an unreachable port).
SIDECARS = [(8336, "gemma4-vision"), (8090, "glm-jinja"), (8100, "bonsai-ternary")]


def read_gpu_util() -> int | None:
    """Max GPU utilization % across cards (for 'in-flight' detection). None if the load is not known: `nvidia-smi` is missing,
    fails, names no load for one of the cards, or does not number them from 0 without a gap, so that one is missing or is there
    twice: any of them may be the one at work. A load of BUSY_UTIL or more that it does name counts all the same, as nothing on
    the other cards could make it less. Cached ~2s. Never raises."""
    now = time.time()
    hit = _util_cache.get("u")
    if hit is not None and (now - hit[0]) < 2.0:
        return hit[1]
    val = None
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,index", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5)
        cards = [[card_value(x.strip()) for x in line.split(",")] for line in r.stdout.splitlines() if line.strip()]
        vals = [card[0] for card in cards if card[0] is not None and card[0] >= 0]
        whole = r.returncode == 0 and len(vals) == len(cards) and {tuple(card[1:]) for card in cards} == {(n,) for n in range(len(cards))}
        if vals and (max(vals) >= BUSY_UTIL or whole):
            val = max(vals)
    except Exception:
        pass
    _util_cache["u"] = (now, val)
    return val


_sidecar_busy_cache = {}


def _sidecar_busy(port) -> bool | None:
    """True iff the sidecar on `port` has an ACTIVE inbound request — i.e. an ESTABLISHED TCP
    connection whose LOCAL (source) port is the sidecar port (a client mid-request holds the
    connection open during generation). None if `ss` gave no answer, so that this is not known: it is missing, takes
    too long, or lists nothing and ends with an error. A listed connection counts also if `ss` ended with an error.
    Cached ~2s. Never raises.

    This REPLACES the old heuristic that marked a sidecar in-flight from GLOBAL gpu-busyness,
    which mislabeled an idle resident sidecar (e.g. gemma4-vision :8336) as 'in-flight' whenever
    ANYTHING else used the GPU — the sidecar's own port, not the GPU, is the honest signal."""
    now = time.time()
    hit = _sidecar_busy_cache.get(port)
    if hit is not None and (now - hit[0]) < 2.0:
        return hit[1]
    busy = None
    try:
        r = subprocess.run(["ss", "-tnH", "state", "established", f"( sport = :{port} )"],
                           capture_output=True, text=True, timeout=3)
        if r.stdout.strip() or r.returncode == 0:   # a connection in the list counts whatever the exit status
            busy = bool(r.stdout.strip())
    except Exception:
        pass
    _sidecar_busy_cache[port] = (now, busy)
    return busy


def read_ps() -> list:
    """Loaded models (in VRAM) from ollama /api/ps. Never raises: an empty Rows with `unread` set if ollama does not answer with a
    list of models, so that nobody takes it for one that has none loaded."""
    try:
        r = urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=5)
        found = load_json(r.read().decode())["models"]
        if isinstance(found, list):
            return found
    except Exception:
        pass
    return Rows(unread=1)


def read_tags() -> list:
    """All pulled model NAMES (on disk) from ollama /api/tags, None for a row that names no model. Never raises: an empty Rows with
    `unread` set if ollama does not answer with a list of models."""
    try:
        r = urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5)
        found = load_json(r.read().decode())["models"]
        if isinstance(found, list):
            return [m["name"] if is_model(m) else None for m in found]
    except Exception:
        pass
    return Rows(unread=1)


def read_tags_full() -> list:
    """Raw pulled-model records (name + size + details) from ollama /api/tags. Safe: [] on any error."""
    try:
        r = urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5)
        found = load_json(r.read().decode())["models"]
        return found if isinstance(found, list) else []
    except Exception:
        return []


def _sidecar_vram_mb(port) -> int | None:
    """Get the VRAM usage (MB) of the llama-server process on `port`; 0 if nvidia-smi lists it on no card, and None if that is not known:
    the process was not found, nvidia-smi gave no answer, or no number for one of its rows. Caches results for ~15s to avoid hammering nvidia-smi."""
    now = time.time()
    hit = _sidecar_vram_cache.get(port)
    if hit is not None and (now - hit[0]) < 15.0:
        return hit[1]
    
    vram_mb = None
    try:
        # Find the llama-server PID(s) serving this port (pgrep may return several).
        pgrep_cmd = ["pgrep", "-f", f"llama-server.*--port {port}"]
        result = subprocess.run(pgrep_cmd, capture_output=True, text=True, timeout=5)

        pids = {p.strip() for p in result.stdout.split("\n") if p.strip()} if result.returncode == 0 else set()
        if pids:
            # SUM every nvidia-smi compute-app row for our PID(s). A model spanning BOTH cards lists the
            # same pid can appear once per accelerator; sum every row to avoid undercounting.
            nvidia_cmd = ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"]
            result = subprocess.run(nvidia_cmd, capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                rows = [line.split(",", 1) for line in result.stdout.split("\n") if "," in line]
                vram_mb = sum(int(memory) for pid, memory in rows if pid.strip() in pids)
    except Exception:
        pass  # not known
    
    _sidecar_vram_cache[port] = (now, vram_mb)
    return vram_mb


def read_sidecars() -> list:
    """Query the known llama-server sidecar endpoints (OpenAI-style /v1/models) and return a record per LOADED
    (responding) sidecar. Safe: [] on ANY error (an asleep/unbound sidecar just isn't listed)."""
    out = []
    for port, label in SIDECARS:
        try:
            r = urllib.request.urlopen(f"http://localhost:{port}/v1/models", timeout=2)
            data = load_json(r.read().decode()).get("data", [])
            for m in data:
                mid = m.get("id") or label
                # Get VRAM usage for this sidecar
                mb = _sidecar_vram_mb(port)
                gb = None if mb is None else round(mb / 1024.0, 1)
                # in-flight = THIS sidecar's port has a live request (not global GPU busyness)
                out.append({"name": mid, "port": port, "gb": gb, "busy": _sidecar_busy(port)})
        except Exception:
            continue          # sidecar down/asleep → skip, never raise
    return out


def build_installed(tag_models: list) -> list:
    """PURE composer: raw /api/tags records → InstalledModel inventory, sorted by size (largest first).
    No I/O — the unit-test target. Missing fields degrade to safe defaults, never raise. A row that names no model is left out, and
    `unusable` of the result counts it."""
    out = Rows(unusable=sum(not is_model(m) for m in tag_models or []))
    for m in filter(is_model, tag_models or []):
        det = m.get("details") if isinstance(m.get("details"), dict) else {}
        modified = str(m.get("modified_at", "") or "")[:10]   # date portion of the RFC3339 stamp
        out.append(InstalledModel(
            name=m["name"],
            size_gb=round(amount(m.get("size")) / 1e9, 1),
            family=str(det.get("family", "") or ""),
            quant=str(det.get("quantization_level", "") or ""),
            param_size=str(det.get("parameter_size", "") or ""),
            modified=modified,
        ))
    out.sort(key=lambda x: x.size_gb, reverse=True)
    return out


def installed_models() -> list:
    """Convenience: every model on disk (name + size + family/quant/params/modified), largest first."""
    return build_installed(read_tags_full())


def _idle_in(expires_at, now_epoch: float) -> str:
    """Human 'time until ollama idle-unloads it' from an RFC3339 expires_at; '' if past/unparseable."""
    if not expires_at:
        return ""
    try:
        exp = datetime.datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        secs = exp.timestamp() - now_epoch
        if secs <= 0:
            return ""
        if secs < 90:
            return f"{int(secs)}s"
        if secs < 5400:
            return f"{int(secs / 60)}m"
        return f"{int(secs / 3600)}h"
    except Exception:
        return ""


def _on_cpu(model: dict) -> str:
    """How much of a model of /api/ps is not in the memory of a card: "all", "part" or "". `size_vram` is as much as `size` if ollama has
    put the whole model there. If the key is missing or is no amount it is not known: "untold"."""
    value = model.get("size_vram")
    on_card = amount(value)   # 0 also for what is no amount
    if not on_card:
        return "untold" if isinstance(value, bool) or value not in (0, "0") else "all"
    return "part" if on_card < amount(model.get("size")) else ""


def build_model_states(ps_models: list, tag_names: list, now_epoch: float, gpu_busy: bool | None = False, sidecars=None) -> list:
    """PURE composer: loaded models (from /api/ps) first, then the cold on-disk models.
    gpu_busy → loaded models are marked in-flight (busy) since the GPU is actively computing; None → so is their busy: not known.
    Nor is that of a model with nothing on a card, or of which that is not known, whatever the load: it need not be its own. One that is partly there is busy with the
    card, but an idle card does not make it idle: while it works the card waits for the CPU, so its load can stay below any limit.
    
    New: sidecars parameter accepts a list of sidecar records from read_sidecars() and appends them
    as LOADED ModelStates after ollama-loaded models but before cold on-disk models.
    A row of /api/ps that names no model is left out, and `unusable` of the result counts it; so is a name on disk that is none, for
    which `disk_unusable` is the count."""
    states = Rows(unusable=sum(not is_model(m) for m in ps_models))
    loaded_names = set()
    for m in filter(is_model, ps_models):
        name = m["name"]
        loaded_names.add(name)
        on_cpu = _on_cpu(m)
        states.append(ModelState(
            name=name,
            loaded=True,
            gb=round(amount(m.get("size")) / 1e9, 1),
            idle_in=_idle_in(m.get("expires_at", ""), now_epoch),
            busy=None if on_cpu in ("all", "untold") or on_cpu and not gpu_busy else gpu_busy,
            on_cpu=on_cpu,
        ))
    
    # NEW: sidecars are loaded local models too (llama-server, not ollama)
    for sc in (sidecars or []):
        nm = f"{sc.get('name','?')} (:{sc.get('port','?')})"   # port in the name → distinguishable from ollama
        gb = sc.get("gb", 0.0)  # Use the actual VRAM value from read_sidecars()
        # in-flight from the sidecar's OWN active request, NOT global gpu_busy (fixes the
        # gemma4-vision false-'in-flight' the owner spotted when the eval was using the GPUs).
        busy = sc.get("busy", False)
        states.append(ModelState(name=nm, loaded=True, gb=gb, idle_in="", busy=None if busy is None else bool(busy),   # None: not known
                                 sidecar=True))
    
    disk_names = [name for name in tag_names if isinstance(name, str) and name.strip()]
    states.disk_unusable = len(tag_names) - len(disk_names)
    for name in disk_names:
        if name not in loaded_names:
            states.append(ModelState(name=name, loaded=False))
    return states


def list_models() -> list:
    """Convenience: current fleet-model states (loaded + cold), with in-flight detection. `unread` is set as by read_ps(),
    `disk_unread` as by read_tags(), and `unusable` and `disk_unusable` as by build_model_states()."""
    ps, tags, now = read_ps(), read_tags(), time.time()
    # After the lists, which can take seconds: a request that starts meanwhile is still seen, unless the load comes from the cache.
    # The sidecars are asked after it, so for `u` the load is older by what they take.
    util = read_gpu_util()
    states = build_model_states(ps, tags, now, gpu_busy=None if util is None else util >= BUSY_UTIL, sidecars=read_sidecars())
    states.unread, states.disk_unread = getattr(ps, "unread", 0), getattr(tags, "unread", 0)
    return states
