# The same fleet from a phone

This page is a part of the [README](../README.md#the-same-fleet-from-a-phone), moved here in the same words. Only the links were adjusted.

The shipped `tui/serve.sh` wrapper has no authentication and binds `127.0.0.1`
(loopback only) by default. Install the TUI dependencies before running it. Set
`FLEET_TUI_SERVE_HOST=0.0.0.0` explicitly to bind all interfaces, and configure a
host firewall to admit only trusted clients. Add authenticated access before
allowing untrusted clients; this package does not install or verify those controls.
The phone captures below show my separate layout. It is the same data the
terminal shows, re-laid-out for a narrow screen: cards stack, the model kanban becomes sections, and
the wide tables scroll rather than truncate.

**Local and cloud legs in one view.** Twenty-three local model tags across two boxes, four cloud legs
in session, and the best measured rate per model per box — the same `box-a` / `box-b` split the
throughput log above uses.

<img src="mobile/mirror-models-local-and-cloud.png" width="380" alt="Phone view: MODELS panel showing in-flight, loaded and idle local tags, four cloud legs in session, and best tok/s per box">

**A remote box, in full.** The second box reported over the LAN: uptime, kernel, CPU and memory,
runtime service state, sidecars, and both of its GPUs with their separate thermal and power readings.

<img src="mobile/mirror-host-panel.png" width="380" alt="Phone view: the second box's host panel with link, system, runtime, sidecar and dual-GPU sections">

<details>
<summary><b>More panels from the same session — click to expand</b></summary>

<br>

These are the remaining views from the same capture session: governance and lane tables, downloads,
receipts, inbox and alerts, and the per-box job and device panels. They are included for completeness
rather than because each needs commentary.

<p>
<img src="mobile/mirror-panel-01.png" width="300">
<img src="mobile/mirror-panel-02.png" width="300">
<img src="mobile/mirror-panel-03.png" width="300">
<img src="mobile/mirror-panel-04.png" width="300">
<img src="mobile/mirror-panel-05.png" width="300">
<img src="mobile/mirror-panel-06.png" width="300">
<img src="mobile/mirror-panel-07.png" width="300">
<img src="mobile/mirror-panel-08.png" width="300">
<img src="mobile/mirror-panel-09.png" width="300">
<img src="mobile/mirror-panel-10.png" width="300">
<img src="mobile/mirror-panel-11.png" width="300">
<img src="mobile/mirror-panel-12.png" width="300">
</p>

</details>

*Host names, LAN addresses and box nicknames are substituted, not masked: the address bar reads
`box-a.lan` and remote addresses use the RFC 5737 documentation range, which is the same replacement
this repository's own publish scanner treats as sanctioned. What is substituted is the VALUE.
Field and key NAMES stay intact, because a key name is the interface a delegate codes against:
aliasing the name instead of the value produces code that compiles against a schema that does
not exist, which is a second failure bought for nothing. Every reading is real. As with the
terminal screenshots above, this is a newer in-house build than the `tui/` sources exported here — the
exported `tui/fleet_tui/serve.py` wraps `textual-serve` and gives an adopter the same
serve-to-the-LAN capability, not this exact layout.*
