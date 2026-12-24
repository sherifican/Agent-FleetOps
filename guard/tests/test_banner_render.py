"""Gate for guard/banner_render.py — the PNG must still be the SVG that is in the tree.

The module ships a --selftest, and this is the pytest-collected caller for it plus a NAMED mutation
arm of its own: `stale-png`, where the SVG is edited and the PNG is left alone. That pair is
indistinguishable from a correct pair by every other property the checker measures — same size,
same picture, same alpha — which is exactly why the stamp exists and why this arm is the one worth
naming.

The fixture is built here rather than copied from the module, so the arm exercises `check()` the way
a caller would.
"""
import hashlib
import importlib.util
import math
import os
import pathlib
import shutil
import struct
import subprocess
import zlib

import pytest

MODULE_PATH = pathlib.Path(__file__).resolve().parent.parent / "banner_render.py"
_spec = importlib.util.spec_from_file_location("banner_render", MODULE_PATH)
banner_render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(banner_render)

SVG_BODY = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 2" width="4" height="2"><rect width="4" height="2" rx="1"/></svg>'
CLEAR = (0, 0, 0, 0)
SOLID = (14, 13, 24, 255)
W, H = 8, 4          # 2x the 4x2 viewBox


def _png(w, h, pixels):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(pixels[y * w + x])

    def chunk(tag, body):
        return (struct.pack(">I", len(body)) + tag + body +
                struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw)))
            + chunk(b"IEND", b""))


def _trio(root, svg_body=SVG_BODY, stamp_of=None, stamp=True):
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "banner.svg").write_text(svg_body, encoding="utf-8")
    pixels = [SOLID] * (W * H)
    for i in (0, W - 1, W * (H - 1), W * H - 1):
        pixels[i] = CLEAR
    (docs / "banner.png").write_bytes(_png(W, H, pixels))
    if stamp:
        body = stamp_of if stamp_of is not None else svg_body
        png_digest = hashlib.sha256((docs / "banner.png").read_bytes()).hexdigest()
        (docs / "banner.stamp").write_text(
            "svg %s\npng %s\n" % (hashlib.sha256(body.encode()).hexdigest(), png_digest),
            encoding="utf-8")
    return root


def test_a_consistent_trio_passes(tmp_path):
    code, report = banner_render.check(str(_trio(tmp_path)))
    assert code == 0, report


@pytest.mark.parametrize('namespace', ['', ' xmlns="urn:other"'])
def test_banner_requires_svg_namespace(tmp_path, namespace):
    body = SVG_BODY.replace(' xmlns="http://www.w3.org/2000/svg"', namespace)
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report


def test_stale_png_mutation_goes_red(tmp_path):
    """THE NAMED MUTATION `stale-png`: edit the SVG, leave the PNG and stamp behind it."""
    root = _trio(tmp_path)
    (root / "docs" / "banner.svg").write_text(
        SVG_BODY.replace("<rect ", "<rect x='1' "), encoding="utf-8")
    code, report = banner_render.check(str(root))
    assert code == 1, report
    assert any("STALE" in line for line in report), report


def test_a_missing_stamp_is_unmeasured_not_a_pass(tmp_path):
    root = _trio(tmp_path, stamp=False)
    code, report = banner_render.check(str(root))
    assert code == 2, report


def test_the_shipped_selftest_still_passes():
    """The module's own mutation set, run from its pytest caller rather than only from the runner."""
    assert banner_render._selftest() == 0


def test_a_swapped_png_is_caught_even_when_the_svg_is_untouched(tmp_path):
    """The stamp records which SVG the stamp was written for. Nothing identifies the PNG.

    So a PNG replaced, re-rendered elsewhere, or corrupted in a way that still parses passes every
    check: geometry matches the viewBox, the corners are still clear, and freshness compares the
    stamp to the SVG — which nobody touched. The check reports "matches its source" about an image
    it never hashed. The replacement below keeps the geometry and the transparent corners and
    changes only the interior pixels, so it is exactly the case the other arms cannot see.
    """
    root = _trio(tmp_path)
    code, report = banner_render.check(str(root))
    assert code == 0, ("CONTROL: the untouched trio passes", report)

    other = [(20, 19, 30, 255)] * (W * H)
    for i in (0, W - 1, W * (H - 1), W * H - 1):
        other[i] = CLEAR
    (root / "docs" / "banner.png").write_bytes(_png(W, H, other))

    code, report = banner_render.check(str(root))
    assert code != 0, ("a PNG that is not the one the stamp vouches for must not pass", report)
    assert any("PNG" in line or "png" in line for line in report), report


def test_an_old_single_hash_stamp_is_unmeasured_not_a_silent_pass(tmp_path):
    """A stamp written before PNG identity existed cannot vouch for the PNG.

    Treating it as a pass would make every tree that has not re-rendered look verified. It is a
    cannot-check, which in this subsystem is worse than a violation and must be reported as such.
    """
    root = _trio(tmp_path)
    (root / "docs" / "banner.stamp").write_text(
        hashlib.sha256(SVG_BODY.encode()).hexdigest(), encoding="utf-8")
    code, report = banner_render.check(str(root))
    assert code == 2, ("a stamp that cannot identify the PNG is UNMEASURED", report)


def test_the_render_script_does_not_discard_the_checkers_verdict():
    """The render script ends by running the checker, and swallowed its exit status.

    By then the PNG has already been replaced, so a red check left a bad banner in the tree while
    the script exited 0 — a verdict that cannot change the outcome, which is the same defect as a
    guard that never fires. This is a source assertion rather than an end-to-end run because the
    real script needs a headless browser, which this suite deliberately does not require; it can
    still fail, and it fails on exactly the construct that caused the defect.
    """
    script = (pathlib.Path(banner_render.__file__).resolve().parent.parent
              / "docs" / "render_banner.sh").read_text(encoding="utf-8")
    checker_lines = [ln for ln in script.splitlines() if "banner_render.py" in ln
                     and not ln.strip().startswith("#")]
    assert checker_lines, "CONTROL: the script must actually invoke the checker"
    for ln in checker_lines:
        assert "|| true" not in ln and "|| :" not in ln, (
            "the checker's verdict must reach the caller, not be discarded: " + ln.strip())


def test_a_stamp_with_only_a_png_digest_does_not_pass(tmp_path):
    """Adversarial review, B1: a PNG-only stamp bypassed SVG identity entirely.

    The first version guarded the SVG comparison behind `recorded.get("svg")`, so a stamp carrying
    only a matching PNG digest skipped the SVG check, fell through to a matching PNG, and reported
    "rendered from the current banner.svg" — about an SVG it had never compared.
    """
    root = _trio(tmp_path)
    png_digest = hashlib.sha256((root / "docs" / "banner.png").read_bytes()).hexdigest()
    (root / "docs" / "banner.stamp").write_text("png %s\n" % png_digest, encoding="utf-8")
    code, report = banner_render.check(str(root))
    assert code == 2, ("a stamp that cannot identify the SVG is UNMEASURED", report)


def test_both_halves_of_a_wrong_stamp_are_reported_not_just_the_first(tmp_path):
    """Adversarial review, B2: an if/elif chain let one identity failure hide the other.

    With both digests wrong the SVG branch fired and the PNG problem was never mentioned, so a reader
    fixing the named problem would still be left with an unverified image.
    """
    root = _trio(tmp_path)
    (root / "docs" / "banner.stamp").write_text(
        "svg %s\npng %s\n" % ("0" * 64, "1" * 64), encoding="utf-8")
    code, report = banner_render.check(str(root))
    assert code != 0, report
    blob = "\n".join(report)
    assert "banner.svg" in blob and "banner.png" in blob, \
        ("both identities must be named, not just the first to fail", report)


def test_the_checkers_exit_status_really_becomes_the_scripts_exit_status(tmp_path):
    """Adversarial review: the arm above greps the script's text, and text is not behaviour.

    `|| true` is one way to discard a status. `set +e`, an `if` wrapper, or a trailing `exit 0`
    are others, and every one of them passes a grep for `|| true`. So this arm runs the real
    script and reads what the shell actually returns.

    No headless browser is needed: the script takes CHROME from the environment, so a stub that
    writes the bytes Chrome would write is enough to reach the final line. The checker is stubbed
    to a known non-zero status, and the test asserts the script returns THAT status — not merely
    that it is non-zero, so a script that failed earlier for an unrelated reason cannot pass.
    """
    repo = pathlib.Path(banner_render.__file__).resolve().parent.parent
    sandbox = tmp_path / "tree"
    (sandbox / "docs").mkdir(parents=True)
    (sandbox / "guard").mkdir(parents=True)
    shutil.copy2(repo / "docs" / "render_banner.sh", sandbox / "docs" / "render_banner.sh")
    (sandbox / "docs" / "banner.svg").write_text(SVG_BODY, encoding="utf-8")

    chrome = tmp_path / "fake_chrome.sh"
    chrome.write_text(
        '#!/usr/bin/env bash\n'
        'for arg in "$@"; do\n'
        '  case "$arg" in --screenshot=*) out="${arg#--screenshot=}" ;; esac\n'
        'done\n'
        '[ -n "$out" ] || exit 9\n'
        'printf "not really a png but not empty either" > "$out"\n',
        encoding="utf-8")
    chrome.chmod(0o755)

    checker = sandbox / "guard" / "banner_render.py"

    def run_with_checker_exiting(status):
        checker.write_text(f"import sys\nsys.exit({status})\n", encoding="utf-8")
        return subprocess.run(["bash", "docs/render_banner.sh"], cwd=str(sandbox),
                              env={**os.environ, "CHROME": str(chrome)},
                              capture_output=True, text=True)

    ok = run_with_checker_exiting(0)
    assert ok.returncode == 0, (
        "CONTROL: with a passing checker the script must succeed, or this fixture proves nothing "
        f"about status propagation:\n{ok.stdout}\n{ok.stderr}")
    assert (sandbox / "docs" / "banner.png").exists(), "CONTROL: the render step actually ran"

    for status in (1, 2, 3):
        red = run_with_checker_exiting(status)
        assert red.returncode == status, (
            f"the checker exited {status} and the script returned {red.returncode}; a swallowed "
            f"verdict leaves a bad banner in the tree behind a clean exit:\n{red.stderr}")


# Alpha fixtures deliberately rasterize by sampling the SVG circle equation;
# they do not call the checker's shape parser or pixel classification helpers.
def _shape_trio(root, *, x=0, y=0, width=120, height=32, radius=8, stroke=0):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 32">'
           f'<defs><rect width="1" height="1"/></defs>'
           f'<rect x="{x}" y="{y}" width="{width}" height="{height}" '
           f'rx="{radius}" fill="#123456" stroke="#123456" '
           f'stroke-width="{stroke}"/></svg>')
    pixels = []
    for py in range(64):
        for px in range(240):
            hits = 0
            for sy in (0.125, 0.375, 0.625, 0.875):
                for sx in (0.125, 0.375, 0.625, 0.875):
                    u, v = (px + sx) / 2, (py + sy) / 2
                    cx = min(max(u, x + radius), x + width - radius)
                    cy = min(max(v, y + radius), y + height - radius)
                    hits += ((u - cx)**2 + (v - cy)**2 <= (radius + stroke/2)**2)
            pixels.append((14, 13, 24, round(255 * hits / 16)))
    docs = root / "docs"
    docs.mkdir(parents=True)
    (docs / "banner.svg").write_text(svg, encoding="utf-8")
    _write_shape_png(root, pixels)
    code, report = banner_render.check(str(root))
    assert code == 0, ("CONTROL: independently sampled shape must pass", report)
    return pixels


def _write_shape_png(root, pixels):
    docs = root / "docs"
    (docs / "banner.png").write_bytes(_png(240, 64, pixels))
    # Re-stamp each corruption: identity checks cannot supply a spurious RED.
    (docs / "banner.stamp").write_text("".join(
        f"{kind} {hashlib.sha256((docs / ('banner.' + kind)).read_bytes()).hexdigest()}\n"
        for kind in ("svg", "png")), encoding="utf-8")


def test_painted_shape_rejects_an_interior_transparent_block(tmp_path):
    pixels = _shape_trio(tmp_path)
    # Lower-right blank region, scaled to this fixture from the host failure.
    for y in range(51, 61):
        for x in range(25, 230):
            pixels[y * 240 + x] = CLEAR
    _write_shape_png(tmp_path, pixels)
    code, report = banner_render.check(str(tmp_path))
    assert code == 1, report
    assert any("interior" in line for line in report), report


def test_painted_shape_rejects_one_nonopaque_interior_pixel(tmp_path):
    pixels = _shape_trio(tmp_path)
    for alpha in (0, 254):
        pixels[32 * 240 + 120] = (14, 13, 24, alpha)
        _write_shape_png(tmp_path, pixels)
        code, report = banner_render.check(str(tmp_path))
        assert code == 1, (alpha, report)
        assert any("interior" in line for line in report), report


def test_painted_shape_rejects_opaque_corners(tmp_path):
    pixels = _shape_trio(tmp_path)
    for i in (0, 239, 63 * 240, 64 * 240 - 1):
        pixels[i] = SOLID
    _write_shape_png(tmp_path, pixels)
    code, report = banner_render.check(str(tmp_path))
    assert code == 1, report
    assert any("corner pixels" in line for line in report), report


def test_painted_shape_rejects_one_nontransparent_exterior_pixel(tmp_path):
    pixels = _shape_trio(tmp_path)
    # Outside the circular edge, but not one of the four legacy corner probes.
    for alpha in (1, 255):
        pixels[1 * 240 + 1] = (14, 13, 24, alpha)
        _write_shape_png(tmp_path, pixels)
        code, report = banner_render.check(str(tmp_path))
        assert code == 1, (alpha, report)
        assert any("exterior" in line for line in report), report


def test_painted_shape_uses_svg_position_size_radius_and_stroke(tmp_path):
    for name, geom in (
        ("inset", dict(x=5, y=3, width=110, height=26, radius=4)),
        ("stroke", dict(x=5, y=3, width=110, height=26, radius=9, stroke=1.5)),
    ):
        root = tmp_path / name
        pixels = _shape_trio(root, **geom)
        pixels[32 * 240 + 4] = SOLID  # margin created by x=5, away from corners
        _write_shape_png(root, pixels)
        code, report = banner_render.check(str(root))
        assert code == 1, (name, report)
        assert any("exterior" in line for line in report), report


def test_painted_shape_has_no_tolerance_along_aligned_straight_edges(tmp_path):
    pixels = _shape_trio(tmp_path)
    for x, y in ((120, 0), (0, 32), (239, 32), (120, 63)):
        altered = list(pixels)
        altered[y * 240 + x] = CLEAR
        _write_shape_png(tmp_path, altered)
        code, report = banner_render.check(str(tmp_path))
        assert code == 1, ((x, y), report)
        assert any("interior" in line for line in report), report



def test_painted_shape_accepts_correct_antialiased_png(tmp_path):
    pixels = _shape_trio(tmp_path, x=5, y=3, width=110, height=26, radius=9, stroke=1.5)
    assert any(0 < pixel[3] < 255 for pixel in pixels), "CONTROL: real AA samples exist"
    assert any(pixel[3] == 0 for pixel in pixels), "CONTROL: exterior is present"
    assert any(pixel[3] == 255 for pixel in pixels), "CONTROL: interior is present"


def test_painted_shape_unsupported_geometry_keeps_existing_checks(tmp_path):
    root = _trio(tmp_path)
    svg = root / "docs" / "banner.svg"
    for body in (SVG_BODY.replace('<rect ', '<rect transform="translate(1)" '),
                 SVG_BODY.replace('<svg ', '<svg stroke="black" stroke-width="1.5" ')):
        svg.write_text(body, encoding="utf-8")
        code, report = banner_render.check(str(root))
        assert code == 2, report
        assert any("cannot derive painted ground" in line for line in report), report
        assert any("STALE" in line for line in report), report


def test_ground_refuses_unmodeled_paint(tmp_path):
    for attribute in ('fill', 'stroke'):
        for paint in ('transparent', 'url(#gradient)', 'currentColor',
                      'rgba(0,0,0,0)', '#1230', 'inherit'):
            body = SVG_BODY.replace('<rect ', f'<rect {attribute}="{paint}" ')
            root = _trio(tmp_path, svg_body=body)
            code, report = banner_render.check(str(root))
            assert code == 2, (attribute, paint, report)
            assert any('cannot derive painted ground' in line for line in report), report
    body = SVG_BODY.replace('<svg ', '<svg fill="currentColor" ')
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report
    assert any('unsupported svg attributes' in line for line in report), report


def test_ground_accepts_explicit_opaque_solid_fills(tmp_path):
    for paint in ('#123', '#123456', '#AbCdEf', 'black', 'WHITE'):
        body = SVG_BODY.replace('<rect ', f'<rect fill="{paint}" ')
        code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
        assert code == 0, (paint, report)


GRADIENT_STOPS = ('<stop offset="0%" stop-color="#0a0b12"/>'
                  '<stop offset="100%" stop-color="#12101e"/>')


def _gradient_svg(*, kind='linearGradient', stops=GRADIENT_STOPS,
                  gradient_attrs='', ground_attrs='', fill='url(#bg)'):
    # The real banner's two stops and percentage endpoints, with small geometry
    # for an independently constructed alpha fixture. No browser is involved.
    return (f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 4 2">'
            f'<defs><{kind} id="bg" x1="0%" y1="0%" x2="100%" y2="100%" '
            f'{gradient_attrs}>{stops}</{kind}></defs>'
            f'<rect width="4" height="2" rx="1" fill="{fill}" {ground_attrs}/></svg>')


@pytest.mark.parametrize('kind', ['linearGradient', 'radialGradient'])
def test_ground_accepts_real_banner_gradient_form(tmp_path, kind):
    root = _trio(tmp_path, svg_body=_gradient_svg(kind=kind))
    code, report = banner_render.check(str(root))
    if kind == 'radialGradient':
        assert code == 2, report
        assert any('radial focal geometry' in line for line in report)
        return
    assert code == 0, report
    assert any('alpha shape' in line for line in report), report
    assert not any('UNMEASURED' in line for line in report), report


@pytest.mark.parametrize('stops,attrs', [
    ('<stop stop-color="#abc"/>', ''),
    ('<stop stop-color="WHITE" stop-opacity="1.0"/>', 'opacity="1" fill-opacity="1"'),
    ('<stop style="stop-color: #123456; stop-opacity: 1"/>',
     'style="opacity: 1; fill-opacity: 1;"'),
])
def test_ground_accepts_bounded_opaque_gradient_styles(tmp_path, stops, attrs):
    body = _gradient_svg(stops=stops, gradient_attrs=attrs)
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 0, report


@pytest.mark.parametrize('change', [
    {'stops': GRADIENT_STOPS.replace('offset="0%"', 'offset="0%" stop-opacity="0.5"')},
    {'stops': GRADIENT_STOPS.replace('offset="0%"', 'offset="0%" style="stop-opacity: 0.5"')},
    {'stops': GRADIENT_STOPS.replace('#0a0b12', 'transparent')},
    {'stops': GRADIENT_STOPS.replace('#0a0b12', 'rgba(0,0,0,1)')},
    {'stops': GRADIENT_STOPS.replace('#0a0b12', 'currentColor')},
    {'stops': GRADIENT_STOPS.replace('#0a0b12', '#123f')},
    {'stops': GRADIENT_STOPS.replace('#0a0b12', '#123456ff')},
    {'fill': 'url(#missing)'},
    {'kind': 'pattern'},
    {'gradient_attrs': 'href="#other"'},
    {'gradient_attrs': 'xlink:href="#other"'},
    {'gradient_attrs': 'href="https://example.invalid/paint.svg#other"'},
    {'stops': ''},
    {'gradient_attrs': 'opacity="0.5"'},
    {'gradient_attrs': 'fill-opacity="0.5"'},
    {'gradient_attrs': 'style="opacity: 0.5"'},
    {'gradient_attrs': 'style="fill-opacity: 0.5"'},
    {'gradient_attrs': 'style="display: none"'},
    {'gradient_attrs': 'filter="url(#f)"'},
    {'gradient_attrs': 'mask="url(#m)"'},
    {'ground_attrs': 'opacity="0.5"'},
    {'ground_attrs': 'fill-opacity="0.5"'},
    {'ground_attrs': 'style="fill-opacity: 0.5"'},
    {'ground_attrs': 'filter="url(#f)"'},
    {'ground_attrs': 'mask="url(#m)"'},
    {'stops': '<stop stop-color="black" style="stop-color: transparent"/>'},
    {'stops': '<stop stop-color="black" style="stop-opacity: 1; stop-opacity: 0.5"/>'},
    {'stops': '<stop stop-color="black" style="stop-opacity: var(--alpha)"/>'},
    {'stops': '<stop stop-color="black" style="unknown: 1"/>'},
    {'stops': '<stop stop-color="black" stop-opacity="nan"/>'},
    {'stops': '<stop stop-color="black" stop-opacity="0.5" style="stop-opacity: 1"/>'},
    {'stops': '<stop stop-color="black"><animate attributeName="stop-opacity"/></stop>'},
    {'stops': '<stop stop-color="black"/><animate attributeName="opacity"/>'},
    {'stops': '<stop/>'},
    {'stops': '<stop stop-color="black" filter="url(#f)"/>'},
    {'stops': '<stop stop-color="black" stop-opacity="1.1"/>'},
])
def test_ground_refuses_unsupported_gradient_paint(tmp_path, change):
    # Fresh matching stamps ensure paint refusal, rather than stale identity,
    # is the reason this otherwise alpha-correct PNG is not accepted.
    body = _gradient_svg(**change)
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report
    assert any('cannot derive painted ground' in line for line in report), report
    assert not any('STALE' in line for line in report), report


def test_gradient_acceptance_still_checks_pixels(tmp_path):
    root = _trio(tmp_path, svg_body=_gradient_svg())
    assert banner_render.check(str(root))[0] == 0
    # Corrupt an interior alpha byte, then stamp those bytes honestly.
    pixels = [SOLID] * (W * H)
    for i in (0, W - 1, W * (H - 1), W * H - 1, W + 3):
        pixels[i] = CLEAR
    png = root / 'docs' / 'banner.png'
    png.write_bytes(_png(W, H, pixels))
    (root / 'docs' / 'banner.stamp').write_text(
        'svg %s\npng %s\n' % (
            hashlib.sha256((root / 'docs' / 'banner.svg').read_bytes()).hexdigest(),
            hashlib.sha256(png.read_bytes()).hexdigest()))
    code, report = banner_render.check(str(root))
    assert code == 1, report
    assert any('1 non-opaque interior' in line for line in report), report


def test_ground_refuses_ambiguous_gradient_id(tmp_path):
    body = _gradient_svg().replace('</defs>',
        '<radialGradient id="bg"><stop stop-color="black"/></radialGradient></defs>')
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report
    assert any('resolve uniquely' in line for line in report), report


@pytest.mark.parametrize('change', [
    'ground-set', 'ground-visibility', 'ground-display', 'stylesheet-pi',
    'remote-set', 'remote-animate', 'root-visibility', 'stroke-dasharray',
    'radial-focus', 'animateTransform', 'animateMotion', 'animateColor',
    'discard', 'style', 'doctype', 'entity', 'unknown-ground', 'unknown-root',
    'unknown-gradient', 'unknown-stop', 'script', 'event-handler',
])
def test_ground_document_allowlist(tmp_path, change):
    body = _gradient_svg(stops=GRADIENT_STOPS.replace('<stop ', '<stop id="stop" ', 1))
    if change == 'ground-set':
        body = body.replace('fill="url(#bg)" />', 'fill="url(#bg)"><set attributeName="fill" to="transparent"/></rect>')
    elif change in {'ground-visibility', 'ground-display', 'stroke-dasharray', 'unknown-ground'}:
        attr = {'ground-visibility': 'visibility="hidden"', 'ground-display': 'display="none"',
                'stroke-dasharray': 'stroke-dasharray="1 100"', 'unknown-ground': 'paint-order="stroke"'}[change]
        body = body.replace('<rect ', '<rect ' + attr + ' ')
    elif change == 'stylesheet-pi':
        body = '<?xml-stylesheet type="text/css" href="data:text/css,rect%7Bopacity:0.2%7D"?>' + body
    elif change == 'remote-set':
        body = body.replace('</svg>', '<set href="#stop" attributeName="stop-opacity" to="0"/></svg>')
    elif change == 'remote-animate':
        body = body.replace('</svg>', '<animate href="#bg" attributeName="opacity" values="1;0" dur="1s"/></svg>')
    elif change in {'root-visibility', 'unknown-root', 'event-handler'}:
        attr = {'root-visibility': 'visibility="hidden"', 'unknown-root': 'overflow="visible"',
                'event-handler': 'onload="void(0)"'}[change]
        body = body.replace('<svg ', '<svg ' + attr + ' ')
    elif change == 'radial-focus':
        body = body.replace('linearGradient', 'radialGradient').replace('id="bg"', 'id="bg" fx="200%" fy="200%"')
    elif change in {'doctype', 'entity'}:
        body = ('<!DOCTYPE svg>' if change == 'doctype' else '<!DOCTYPE svg [<!ENTITY paint "black">]>') + body
    elif change in {'unknown-gradient', 'unknown-stop'}:
        tag = 'linearGradient' if change == 'unknown-gradient' else 'stop'
        body = body.replace('<' + tag + ' ', '<' + tag + ' visibility="hidden" ', 1)
    else:
        body = body.replace('</svg>', '<' + change + '/></svg>')
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    print(change, code, ' | '.join(report))
    assert code == 2, report
    assert any('cannot derive painted ground' in line for line in report), report
    assert not any('STALE' in line for line in report), report


def test_xml_declaration_preserves_ground_measurement(tmp_path):
    body = '<?xml version="1.0"?>' + _gradient_svg()
    assert banner_render.check(str(_trio(tmp_path, svg_body=body)))[0] == 0


@pytest.mark.parametrize('old,new', [
    ('width="4"', 'width="0_4"'),
    ('width="4"', 'width="４"'),
    ('rx="1"', 'rx="0_1"'),
    ('height="2"', 'height="２"'),
    ('viewBox="0 0 4 2"', 'viewBox="0 0 0_4 2"'),
    ('rx="1"', 'rx="1px"'),
    ('rx="1"', 'rx="1e999"'),
    ('rx="1"', 'rx="nan"'),
    ('rx="1"', 'rx="1."'),
    ('rx="1"', 'rx="1\u00a0"'),
])
def test_banner_refuses_numbers_outside_svg_grammar(tmp_path, old, new):
    # Replace root AND ground occurrences, where present; fresh stamps ensure
    # malformed geometry cannot hide behind an identity failure.
    body = SVG_BODY.replace(old, new)
    assert body != SVG_BODY
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report


@pytest.mark.parametrize('value', ['1e0', '+1.0E+0', '.1e1'])
def test_banner_measures_valid_exponents(tmp_path, value):
    body = SVG_BODY.replace('rx="1"', f'rx="{value}"').replace('4', '4e0')
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 0, report


@pytest.mark.parametrize('body', [
    SVG_BODY.replace('<svg ', '<svg opacity="１" '),
    SVG_BODY.replace('<rect ', '<rect opacity="１" '),
    SVG_BODY.replace('<rect ', '<rect fill-opacity="１" '),
    SVG_BODY.replace('<rect ', '<rect stroke="black" stroke-width="０" stroke-opacity="１" '),
    _gradient_svg(stops='<stop stop-color="black" stop-opacity="１"/>'),
    _gradient_svg(stops='<stop stop-color="black" style="stop-opacity: １"/>'),
    _gradient_svg(gradient_attrs='opacity="１"'),
    _gradient_svg(gradient_attrs='style="fill-opacity: １"'),
    _gradient_svg().replace('x1="0%"', 'x1="０%"'),
    _gradient_svg().replace('offset="0%"', 'offset="０%"'),
])
def test_banner_numeric_paint_uses_the_same_grammar(tmp_path, body):
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report


@pytest.mark.parametrize('attribute', ['offset', 'x1', 'y1', 'x2', 'y2'])
@pytest.mark.parametrize('value', ['50 %', '50%%', '%'])
def test_gradient_rejects_split_or_malformed_percentage(tmp_path, attribute, value):
    original = '100%' if attribute in ('x2', 'y2') else '0%'
    body = _gradient_svg().replace(f'{attribute}="{original}"', f'{attribute}="{value}"', 1)
    assert body != _gradient_svg(), 'positive control: the intended coordinate changed'
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 2, report
    assert any('UNMEASURED' in line and 'unsupported SVG number' in line for line in report), report


@pytest.mark.parametrize('value', ['50%', '50% ', ' 50%', '50 '])
@pytest.mark.parametrize('attribute', ['offset', 'x1'])
def test_gradient_accepts_number_tokens_with_outer_xml_whitespace(tmp_path, attribute, value):
    body = _gradient_svg().replace(f'{attribute}="0%"', f'{attribute}="{value}"', 1)
    code, report = banner_render.check(str(_trio(tmp_path, svg_body=body)))
    assert code == 0, report


# =============================================================================================
# The layout of the shipped banner. The README shows it at 100% of a column that is about 830 px
# wide on a desktop and 360 px or less on a phone: a unit is 0.69 px there and 0.3 px here. In 1200 x 320
# units not everything can be large enough for a phone. The name, the tagline and the counts can be read
# at 360 px, the motto and the labels with effort, the rest cannot. At 830 px all of it can.
#
# `_faults` works on the SVG alone: each text and each shape becomes a box, and boxes may stand
# apart or lie well inside one another. `_picture_faults` then holds those boxes against the PNG,
# because the width of a text depends on the font of the machine that rendered it.
# =============================================================================================

SHIPPED = MODULE_PATH.parents[1] / "docs" / "banner.svg"
MAIN = ("Agent-FleetOps", "A Harness for Multi-Agent Fleets:", "Operational Tooling & Verification")
GITHUB_PAGES = ("#ffffff", "#0d1117")          # light and dark
SIZE = (1200, 320)                             # the owner wants it no taller, on any page
MARGIN, APART, LABEL_GAP = 24, 3, 10           # units; 3 units are 2 px at 830 px. The margin is 26, and a
                                               # box is up to 2 units larger than the letters in it

# (which text, its font size in the banner of v0.1.20, the smallest it may have now). The last column is
# just below what the banner has: a text that is not in this table may not be smaller than 14 units.
SMALLEST = (
    (r">_", 30, 36), (MAIN[0], 54, 72), (MAIN[1], 16, 31), (MAIN[2], 16, 31),
    (r"A check that cannot .*|from a check .*", 12.5, 22),
    (r"MUTATION-PROVEN CORE|FAIL-STOP CONCURRENCY|HASH-VERIFIED PASSBACK", 9.5, 14),
    (r"WHAT'S INSIDE", 11, 16), (r"MIT · .*", 10, 15.5),
    (r"[0-9][0-9,]*", 15, 29),
    (r"protocol specs|guards|skills|tests|measured rows|adoption steps", 11, 22),
    (r"lock, .*|mutation proofs .*|generalized .*|[0-9]+ guard .*|throughput, .*|user-gated, .*", 11, 17),
    (r"no pattern becomes .*", 10.5, 15),
)

# Advance widths in 1/1000 em of the fonts the PNG is rendered with: Liberation Sans, and DejaVu Sans
# Mono for the monospaced lines, where every character has the same.
MONO = 602
REGULAR = {191: "'", 222: "ijl", 278: "ftI .,:;/!", 333: "r·-()", 500: "cksvxyzJ",
           556: "abdeghnopquL0123456789_?", 584: "+>", 611: "FTZ", 667: "ABEKPSVXY&", 722: "wCDHNRU",
           778: "GOQ", 833: "mM", 889: "%", 944: "W"}
BOLD = {238: "'", 278: "ijlI .,/", 333: "ft:;·-()!", 389: "r", 500: "z", 556: "aceksvxyJ0123456789_",
        584: "+>", 611: "bdghnopquFLTZ?", 667: "EPSVXY", 722: "ABCDHKNRU&", 778: "wGOQ", 833: "M",
        889: "m%", 944: "W"}

# Everything a banner may use. A form that is not listed could change what is drawn without a test
# seeing it, so it is refused by name instead of being ignored.
_PAINT = {"fill", "stroke", "stroke-width", "opacity", "fill-opacity", "stroke-opacity"}
_FONT = {"font-family", "font-size", "font-weight", "letter-spacing", "text-anchor"}
_KNOWN = {
    "svg": {"viewBox", "width", "height", "role", "aria-label"}, "defs": set(),
    "linearGradient": {"id", "x1", "y1", "x2", "y2"}, "stop": {"offset", "stop-color"},
    "g": _PAINT | _FONT | {"transform"}, "text": _PAINT | _FONT | {"transform", "x", "y"},
    "rect": _PAINT | {"transform", "x", "y", "width", "height", "rx"},
    "polygon": _PAINT | {"transform", "points"}, "path": _PAINT | {"transform", "d"},
}


def _refuse(what, instead):
    raise AssertionError("docs/banner.svg uses %s, which this test cannot read: %s" % (what, instead))


def _number(node, name, default=None):
    value = node.get(name, default)
    if value is None:
        _refuse("a <%s> without %s" % (node["tag"], name), "write it as an attribute")
    try:
        return banner_render.svg_number(value)
    except ValueError:
        _refuse('%s="%s"' % (name, value), "write a plain number without a unit")


def _colour(value):
    if not banner_render.re.fullmatch(r"#[0-9a-fA-F]{6}", value or ""):
        _refuse("the colour %r" % value, "write it as #rrggbb in a fill or stroke attribute")
    return value


def _shift(transform):
    number = r"([-+]?[0-9]*\.?[0-9]+)"
    found = banner_render.re.fullmatch(
        r"\s*translate\s*\(\s*%s(?:(?:\s*,\s*|\s+)%s)?\s*\)\s*" % (number, number), transform)
    if found is None:
        _refuse('transform="%s"' % transform, "write translate(x, y)")
    return float(found.group(1)), float(found.group(2) or 0)


def _shapes(svg):
    """[one dict for each element] in document order: its tag, text and shift, and its attributes
    with the inherited ones."""
    found = []

    def walk(node, inherited, dx, dy):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag not in _KNOWN or (tag == "svg") != (not found):
            _refuse("a <%s>" % tag, "use only " + ", ".join(sorted(_KNOWN)))
        for name in node.attrib:
            if name not in _KNOWN[tag]:
                _refuse('%s="%s" on a <%s>' % (name, node.get(name), tag),
                        "write size, colour and place as plain attributes")
        if "transform" in node.attrib:
            x, y = _shift(node.get("transform"))
            dx, dy = dx + x, dy + y
        own = {**inherited, **node.attrib}
        own.pop("transform", None)
        found.append({**own, "tag": tag, "dx": dx, "dy": dy, "text": " ".join((node.text or "").split())})
        for child in node:
            if tag == "text":
                _refuse("an element inside a <text>", "write one <text> for each piece")
            walk(child, own if tag in ("svg", "g") else {}, dx, dy)
    walk(banner_render.ET.fromstring(svg), {}, 0, 0)
    return found


def _text_width(s):
    size, text = _number(s, "font-size"), s["text"]
    if "mono" in s.get("font-family", ""):
        units = MONO * len(text)
    else:
        table = BOLD if s.get("font-weight") in ("bold", "600", "700", "800", "900") else REGULAR
        width_of = {c: w for w, chars in table.items() for c in chars}
        for c in text:
            if c not in width_of:
                _refuse("the character %r in %r" % (c, text), "add its width to the table of this test")
        units = sum(width_of[c] for c in text)
    return units * size / 1000 + _number(s, "letter-spacing", "0") * len(text)


def _edge(s):
    """How far the line of a shape reaches beyond its place."""
    return _number(s, "stroke-width", "1") / 2 if s["tag"] != "text" and s.get("stroke") else 0


def _box(s):
    """(left, top, right, bottom) of what is drawn, in units of the picture, or None."""
    if s["tag"] == "text":
        size, wide = _number(s, "font-size"), _text_width(s)
        mono = "mono" in s.get("font-family", "")
        low = any(c in "gjpqy,;_()/" for c in s["text"])
        anchor = s.get("text-anchor", "start")
        if anchor not in ("start", "middle", "end"):
            _refuse('text-anchor="%s"' % anchor, "write start, middle or end")
        x = _number(s, "x", "0") - {"start": 0, "middle": wide / 2, "end": wide}[anchor]
        y = _number(s, "y", "0")
        box = (x, y - size * (0.76 if mono else 0.73), x + wide,
               y + size * ((0.24 if mono else 0.215) if low else 0.015))
    elif s["tag"] == "rect":
        x, y = _number(s, "x", "0"), _number(s, "y", "0")
        box = (x, y, x + _number(s, "width"), y + _number(s, "height"))
    elif s["tag"] in ("polygon", "path"):
        body, number = s.get("points" if s["tag"] == "polygon" else "d", ""), r"-?[0-9]*\.?[0-9]+"
        if s["tag"] == "path" and not banner_render.re.fullmatch(
                r"\s*M\s*{0}[\s,]+{0}\s*L\s*{0}[\s,]+{0}\s*".format(number), body):
            _refuse('d="%s"' % body, "write one line as Mx,y Lx,y")
        values = [float(v) for v in banner_render.re.findall(number, body)]
        if not values or len(values) % 2:
            _refuse("the points %r" % body, "write them as x,y x,y")
        box = (min(values[::2]), min(values[1::2]), max(values[::2]), max(values[1::2]))
    else:
        return None
    edge = _edge(s)
    return (box[0] + s["dx"] - edge, box[1] + s["dy"] - edge, box[2] + s["dx"] + edge, box[3] + s["dy"] + edge)


def _drawn(svg):
    """[(name, box, element)] of all that is painted; the first is the ground."""
    drawn = []
    for s in _shapes(svg):
        box = _box(s)
        if box is not None:
            name = repr(s["text"]) if s["tag"] == "text" else \
                "the %s at %g,%g" % (s["tag"], box[0] + _edge(s), box[1] + _edge(s))
            drawn.append((name, box, s))
    return drawn


def _smallest(text):
    for pattern, _before, now in SMALLEST:
        if banner_render.re.fullmatch(pattern, text):
            return now
    return 14


def _is_count(s):
    return s["tag"] == "text" and banner_render.re.fullmatch(r"[0-9][0-9,]*", s["text"]) is not None


def _contrast(a, b):
    def luminance(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return sum(w * c for w, c in zip((0.2126, 0.7152, 0.0722), parts))
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def _faults(svg):
    """One sentence for each thing a reader could not read, or could not tell from its neighbour."""
    shapes, drawn, faults = _shapes(svg), _drawn(svg), []
    view = tuple(banner_render._svg_viewbox(banner_render.ET.fromstring(svg)))
    outside = tuple(_number(shapes[0], side) for side in ("width", "height"))
    for what, size in (("viewBox", view[2:]), ("width and height", outside)):
        if size != SIZE or view[:2] != (0, 0):
            faults.append("the %s is not %d x %d" % ((what,) + SIZE))
    gradients, current = {}, None
    for s in shapes:
        if s["tag"] == "linearGradient":
            current = gradients.setdefault("url(#%s)" % s.get("id"), [])
        elif s["tag"] == "stop":
            current.append(_colour(s.get("stop-color")))

    def colours(paint):
        return gradients.get(paint) or [_colour(paint)]

    _name, _ground_box, ground = drawn[0]
    for i, (name, a, s) in enumerate(drawn):
        # What lies under it, all of it, and the shape's own fill beside its line.
        under = [t for _n, b, t in drawn[:i] if max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3]) < 0]
        grounds = {c for t in under + [s] if t["tag"] in ("rect", "polygon") for c in colours(t.get("fill"))}
        for key in ("opacity", "fill-opacity", "stroke-opacity"):
            if _number(s, key, "1") != 1:
                faults.append("%s is translucent (%s)" % (name, key))
        if s["tag"] == "text":
            if not s["text"]:
                _refuse("an empty <text>", "remove it")
            smallest = _smallest(s["text"])
            if _number(s, "font-size") < smallest:
                faults.append("%s is smaller than %g units" % (name, smallest))
            if min(_contrast(c, g) for c in colours(s.get("fill")) for g in grounds) < 4.5:
                faults.append("%s is too faint" % name)
        if s.get("stroke") and min(_contrast(c, g) for c in colours(s["stroke"]) for g in grounds) < 3:
            faults.append("the line of %s is too faint" % name)
    for page in GITHUB_PAGES:
        if min(_contrast(c, page) for c in colours(ground.get("stroke"))) < 3:
            faults.append("the border is too faint on a page of %s" % page)

    for i, (name, a, s) in enumerate(drawn):
        for other, b, t in drawn[i + 1:]:
            if i == 0:
                if min(b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3]) < MARGIN:
                    faults.append("%s stands in the margin" % other)
                continue
            if _is_count(s) and t["tag"] == "text" and s["dy"] + float(s["y"]) == t["dy"] + float(t["y"]) \
                    and b[0] >= a[0] and not _is_count(t):
                short = a[2] + LABEL_GAP - b[0]
                if short > 0 and t.get("text-anchor", "start") == "start":
                    more = math.ceil(short)
                    faults.append('%s has no room before its label: move %s to the right by %d, to x="%g", '
                                  'and render again' % (name, other, more, float(t["x"]) + more))
                    continue
            apart = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])
            # Only what is painted later may lie inside: the other way round it would be covered.
            inside = min(b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3]) if s["tag"] != "text" else -1
            if apart < APART and inside < APART:
                faults.append("%s and %s touch or overlap" % (name, other))
    return faults


def _picture_faults(svg, image):
    """Where the PNG and the boxes computed from the SVG disagree."""
    width, height, colortype, rows = image
    bpp, scale, faults = banner_render.CHANNELS[colortype], banner_render.SCALE, []

    def ink(row, left, right):
        left, right = max(left, 0), min(right, width)
        return left < right and any(max(rows[row][left * bpp + c:right * bpp:bpp]) > 60 for c in range(3))

    drawn = _drawn(svg)[1:]
    boxes = [[round(v * scale) for v in (b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2)] for _n, b, _s in drawn]
    for y in range(4 * scale, height - 4 * scale):
        x = side = (26 if min(y, height - y) < 26 * scale else 4) * scale     # the round corners
        for left, right in sorted((b[0], b[2]) for b in boxes if b[1] <= y < b[3]) + [(width - side, width)]:
            if ink(y, x, left):
                return ["the picture has ink at y=%d where the SVG has nothing: is it from another font, "
                        "or from another SVG?" % (y // scale)]
            x = max(x, right)
    for name, (left, top, right, bottom), s in drawn:
        if s["tag"] != "text":
            continue
        end = 0.3 * float(s["font-size"])
        for side, a, b in (("begin", left, left + end), ("end", right - end, right)):
            if not any(ink(y, round(a * scale), round(b * scale))
                       for y in range(round(top * scale), round(bottom * scale))):
                faults.append("%s does not %s in the picture where the SVG says" % (name, side))
    return faults


def _changed(old, new):
    svg = SHIPPED.read_text(encoding="utf-8")
    assert old in svg, "CONTROL: the banner no longer has %s" % old
    return svg.replace(old, new)


@pytest.fixture(scope="module")
def shipped_picture():
    return banner_render.read_png(str(SHIPPED.with_suffix(".png")))


def test_the_shipped_banner_can_be_read():
    svg = SHIPPED.read_text(encoding="utf-8")
    assert [s["text"] for s in _shapes(svg) if s["text"] in MAIN] == list(MAIN)
    assert sum(_is_count(s) for s in _shapes(svg)) == 6
    assert _faults(svg) == []


def test_the_banner_keeps_its_size(shipped_picture):
    """A taller layout was easier to read and was turned down: the banner stays as tall as it was."""
    svg = banner_render.ET.fromstring(SHIPPED.read_text(encoding="utf-8"))
    assert (svg.get("viewBox"), svg.get("width"), svg.get("height")) == ("0 0 1200 320", "1200", "320")
    assert shipped_picture[:2] == (2400, 640)


def test_the_last_line_stands_on_the_line_of_the_badges():
    """They are the last text of the two halves: a few units apart looks like a mistake."""
    texts = {s["text"]: s["dy"] + float(s["y"])
             for s in _shapes(SHIPPED.read_text(encoding="utf-8")) if s["tag"] == "text"}
    last = texts["no pattern becomes automation without a reviewed diff"]
    for badge in ("MUTATION-PROVEN CORE", "FAIL-STOP CONCURRENCY", "HASH-VERIFIED PASSBACK"):
        assert abs(texts[badge] - last) <= 1, badge


def test_no_text_may_become_smaller_than_it_was_in_v0_1_20():
    assert [pattern for pattern, before, now in SMALLEST if now <= before] == []
    texts = [s["text"] for s in _shapes(SHIPPED.read_text(encoding="utf-8")) if s["tag"] == "text"]
    for text in texts:
        assert any(banner_render.re.fullmatch(p, text) for p, _b, _n in SMALLEST), "not in the table: %r" % text


def test_the_picture_of_the_shipped_banner_has_its_text_where_the_svg_says(shipped_picture):
    assert _picture_faults(SHIPPED.read_text(encoding="utf-8"), shipped_picture) == []


@pytest.mark.parametrize("old,new,fault", [
    ('y="240"', 'y="290"', "where the SVG has nothing"),
    (">skills<", ">skills here<", "'skills here' does not end in the picture where the SVG says"),
])
def test_a_picture_that_shows_something_else_is_named(shipped_picture, old, new, fault):
    assert any(fault in found for found in _picture_faults(_changed(old, new), shipped_picture))


TAGLINES = "'%s' and '%s' touch or overlap" % MAIN[1:]


@pytest.mark.parametrize("old,new,fault", [
    ('viewBox="0 0 1200 320"', 'viewBox="0 0 1200 684"', "the viewBox is not 1200 x 320"),
    ('width="1200" height="320"', 'width="1200" height="684"', "the width and height is not 1200 x 320"),
    ('font-size="73"', 'font-size="70"', "'Agent-FleetOps' is smaller than 72 units"),
    ('font-size="32"', 'font-size="30"', "'%s' is smaller than 31 units" % MAIN[1]),
    ('font-size="30"', 'font-size="28"', "'28' is smaller than 29 units"),
    ('font-size="23" fill="#f1f5f9"', 'font-size="21" fill="#f1f5f9"', "'guards' is smaller than 22 units"),
    ('font-size="17.5"', 'font-size="16"', "'mutation proofs are scoped' is smaller than 17 units"),
    ('font-size="14.3"', 'font-size="13"', "'MUTATION-PROVEN CORE' is smaller than 14 units"),
    ('fill="#aab3c7"', 'fill="#70788a"', "'mutation proofs are scoped' is too faint"),
    ('height="30" rx="15" fill="#0b1a12"', 'height="30" rx="15" fill="#2f9e58"',
     "'HASH-VERIFIED PASSBACK' is too faint"),
    ('stroke="#6f7894"', 'stroke="#232a3b"', "the line of the path at 686,48 is too faint"),
    ('stroke="#6f7894"', 'stroke="#232a3b"', "the border is too faint on a page of #0d1117"),
    ('stroke="#6f7894"', 'stroke="#c3cad9"', "the border is too faint on a page of #ffffff"),
    ('stroke="#b388ff"', 'stroke="#b388ff" stroke-opacity="0.55"',
     "the rect at 234,263 is translucent (stroke-opacity)"),
    # text on text, text on a line, text on a badge, badge on badge, the left half on the right half
    ('y="174"', 'y="139"', TAGLINES),
    ('y="174"', 'y="162"', TAGLINES),
    ('y="102.5" width="512.5"', 'y="92" width="512.5"', "'%s' and the rect at 146,92 touch or overlap" % MAIN[0]),
    ('y="240"', 'y="262"', "'from a check that passes.' and the rect at 27,263 touch or overlap"),
    ('x="0" y="38.4"', 'x="0" y="46"', "\"WHAT'S INSIDE\" and the path at 686,48 touch or overlap"),
    ('x="208" y="1" width="201"', 'x="208" y="1" width="212"',
     "the rect at 234,263 and the rect at 447,263 touch or overlap"),
    (">FAIL-STOP CONCURRENCY<", ">FAIL-STOP CONCURRENCY FOR ALL<",
     "the rect at 234,263 and 'FAIL-STOP CONCURRENCY FOR ALL' touch or overlap"),
    ("throughput, limits stated", "throughput, limits stated, sizes and devices stated",
     "'measured rows' and 'throughput, limits stated, sizes and devices stated' touch or overlap"),
    ('font-size="73"', 'font-size="79"', "'Agent-FleetOps' and \"WHAT'S INSIDE\" touch or overlap"),
    ('x="26" y="213"', 'x="16" y="213"', "'A check that cannot fail is indistinguishable' stands in the margin"),
])
def test_a_layout_that_cannot_be_read_is_named(old, new, fault):
    assert fault in _faults(_changed(old, new))


LABELS = ("protocol specs", "guards", "skills", "tests", "measured rows", "adoption steps")


def _longer(label, digits):
    """The banner with a count of DIGITS digits before LABEL. The count is found by its label, so
    stamping a new one does not break a test."""
    svg, found = banner_render.re.subn(r">[0-9]+(</text>\s*<text [^>]*>%s<)" % label, r">%s\1" % ("8" * digits),
                                       SHIPPED.read_text(encoding="utf-8"))
    assert found == 1, "CONTROL: no count before %s" % label
    return svg


@pytest.mark.parametrize("label", LABELS)
def test_a_count_may_grow_to_six_digits(label):
    """Counts end at one line and grow to the left, so no label has to move."""
    assert _faults(_longer(label, 6)) == []


def test_a_count_that_runs_into_the_left_half_is_named():
    assert "'%s' and '88888888' touch or overlap" % MAIN[2] in _faults(_longer("tests", 8))


@pytest.mark.parametrize("label", LABELS)
def test_a_label_too_near_to_its_count_is_told_where_to_go(label):
    place = r'x="([0-9.]+)"([^>]*>%s<)' % label
    svg = SHIPPED.read_text(encoding="utf-8")
    near = banner_render.re.sub(place, lambda m: 'x="%g"%s' % (float(m[1]) - 8, m[2]), svg)
    faults = _faults(near)
    assert near != svg and len(faults) == 1
    told = banner_render.re.fullmatch(
        r"'[0-9]+' has no room before its label: move '%s' to the right by [0-9]+, to (x=\"[0-9.]+\"), "
        r"and render again" % label, faults[0])
    assert told, faults
    assert _faults(banner_render.re.sub(place, told[1] + r"\2", near)) == []


@pytest.mark.parametrize("old,new", [
    ("translate(686, 0)", "translate(686,0)"), ("translate(686, 0)", "translate(686 0)"),
    ("translate(686, 0)", " translate( 686.0 , 0 ) "),
    ('<text x="146" y="139"', '<text opacity="1" x="146" y="139"'),
])
def test_control_another_spelling_of_the_same_layout_is_no_fault(old, new):
    assert _faults(_changed(old, new)) == []


def test_control_a_new_count_of_the_same_length_is_no_fault():
    svg = SHIPPED.read_text(encoding="utf-8")
    nines = banner_render.re.sub(r">[0-9][^<]*<", lambda m: banner_render.re.sub("[0-9]", "9", m.group()), svg)
    assert nines != svg and _faults(nines) == []


FIRST = '<text x="146" y="139"'


@pytest.mark.parametrize("old,new,named", [
    (FIRST, FIRST + ' style="font-size:8px;fill:#12101e"', 'style="font-size:8px;fill:#12101e" on a <text>'),
    (FIRST, FIRST + ' class="small"', 'class="small" on a <text>'),
    (FIRST, FIRST + ' display="none"', 'display="none" on a <text>'),
    (FIRST, FIRST + ' visibility="hidden"', 'visibility="hidden" on a <text>'),
    ("<defs>", "<style>text{font-size:8px}</style><defs>", "a <style>"),
    (">A Harness for", "><tspan>A</tspan> Harness for", "an element inside a <text>"),
    ("translate(686, 0)", "translate(686, 0) scale(0.5)", 'transform="translate(686, 0) scale(0.5)"'),
    ('font-size="32"', 'font-size="32px"', 'font-size="32px"'),
    ('fill="#e2e8f0"', 'fill="lightgray"', "the colour 'lightgray'"),
    ("A Harness for", "À Harness for", "the character 'À'"),
])
def test_a_form_the_layout_test_cannot_read_is_refused_by_name(old, new, named):
    with pytest.raises(AssertionError) as refused:
        _faults(_changed(old, new))
    assert "docs/banner.svg uses " + named in str(refused.value)
    assert "which this test cannot read: " in str(refused.value)
