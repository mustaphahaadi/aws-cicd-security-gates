#!/usr/bin/env python3
"""Generate the pipeline diagrams as SVG, and PNG when Chrome is available.

    python3 docs/diagrams/generate.py        (or: make diagrams)

Standard library only. Icons are embedded, so each SVG is self-contained.
"""

import base64
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"

FONT = "'Helvetica Neue', Helvetica, Arial, 'Liberation Sans', sans-serif"
MONO = "'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

INK = "#232F3E"      # AWS squid ink: primary text and request arrows
MUTED = "#5F6B7A"    # secondary text
FLOW = "#7D8998"     # outbound / supporting arrows
RULE = "#D5DBE1"     # hairlines
PANEL = "#F7F9FA"
PURPLE = "#8C4FFF"   # VPC
TEAL = "#00A4A6"     # region, private subnets
GREEN = "#7AA116"    # public subnets
BLUE = "#147EBA"     # availability zones
ORANGE = "#ED7100"   # compute
RED = "#DD344C"      # security groups, IAM


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    def __init__(self, width, height, title):
        self.w, self.h, self.title = width, height, title
        self.out = []
        self.markers = {}
        self.icon_ids = {}
        self.defs = []

    # -- primitives -----------------------------------------------------------

    def add(self, s):
        self.out.append(s)

    def rect(self, x, y, w, h, fill="none", stroke="none", sw=1.5, r=6, dash=None, opacity=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        extra += f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{extra}/>')

    def text(self, x, y, s, size=14, weight=400, fill=INK, anchor="start", font=FONT, opacity=None):
        extra = f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" font-weight="{weight}" '
                 f'fill="{fill}" text-anchor="{anchor}"{extra}>{esc(s)}</text>')

    def lines(self, x, y, rows, size=13, gap=None, **kw):
        gap = gap or round(size * 1.45)
        for i, row in enumerate(rows):
            self.text(x, y + i * gap, row, size=size, **kw)

    def icon(self, name, cx, cy, size=64, opacity=None):
        if name not in self.icon_ids:
            data = base64.b64encode((ICONS / f"{name}.png").read_bytes()).decode()
            self.icon_ids[name] = f"i-{name}"
            self.defs.append(f'<image id="i-{name}" width="100" height="100" '
                             f'href="data:image/png;base64,{data}"/>')
        s = size / 100
        extra = f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<use href="#i-{name}" transform="translate({cx - size / 2},{cy - size / 2}) scale({s})"{extra}/>')

    def node(self, name, cx, cy, label, sub=None, size=64, side="below", opacity=None):
        """Icon with a bold label and optional muted second line."""
        self.icon(name, cx, cy, size, opacity)
        if side == "below":
            x, y, anchor = cx, cy + size / 2 + 20, "middle"
        elif side == "right":
            x, y, anchor = cx + size / 2 + 12, cy - (2 if sub else -5), "start"
        else:
            x, y, anchor = cx - size / 2 - 12, cy - (2 if sub else -5), "end"
        self.text(x, y, label, size=14, weight=700, anchor=anchor, opacity=opacity)
        if sub:
            subs = sub if isinstance(sub, list) else [sub]
            self.lines(x, y + 18, subs, size=12, fill=MUTED, anchor=anchor, opacity=opacity)

    def _marker(self, color):
        if color not in self.markers:
            mid = f"a{len(self.markers)}"
            self.markers[color] = mid
            self.defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" '
                             f'markerHeight="7" orient="auto-start-reverse">'
                             f'<path d="M0,0.8 L9,5 L0,9.2 z" fill="{color}"/></marker>')
        return self.markers[color]

    def arrow(self, pts, color=INK, sw=2, dash=None, both=False, head=True, opacity=None, r=10):
        """Polyline with rounded corners and an arrowhead on the last point."""
        d = [f"M{pts[0][0]},{pts[0][1]}"]
        for i in range(1, len(pts) - 1):
            (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[i + 1]
            l1 = max(abs(x1 - x0), abs(y1 - y0))
            l2 = max(abs(x2 - x1), abs(y2 - y1))
            rr = min(r, l1 / 2, l2 / 2)
            ax = x1 - rr * (1 if x1 > x0 else -1 if x1 < x0 else 0)
            ay = y1 - rr * (1 if y1 > y0 else -1 if y1 < y0 else 0)
            bx = x1 + rr * (1 if x2 > x1 else -1 if x2 < x1 else 0)
            by = y1 + rr * (1 if y2 > y1 else -1 if y2 < y1 else 0)
            d.append(f"L{ax},{ay} Q{x1},{y1} {bx},{by}")
        d.append(f"L{pts[-1][0]},{pts[-1][1]}")
        m = self._marker(color)
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        extra += f' marker-end="url(#{m})"' if head else ""
        extra += f' marker-start="url(#{m})"' if both else ""
        extra += f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<path d="{" ".join(d)}" fill="none" stroke="{color}" stroke-width="{sw}" '
                 f'stroke-linecap="round" stroke-linejoin="round"{extra}/>')

    def pill(self, cx, cy, s, color=INK, size=12, fill="#FFFFFF", opacity=None, mono=False):
        """Small label that sits on top of an arrow."""
        w = len(s) * size * (0.63 if mono else 0.58) + 16
        extra = f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<g{extra}>')
        self.rect(cx - w / 2, cy - 11, w, 22, fill=fill, stroke=color, sw=1, r=11)
        self.text(cx, cy + 4, s, size=size, weight=600, fill=color, anchor="middle",
                  font=MONO if mono else FONT)
        self.add("</g>")

    def group(self, x, y, w, h, label, color, fill="none", dash=None, sw=1.5, opacity=None, label_pos="tl", sub=None):
        """AWS-style boundary box with a coloured label."""
        self.rect(x, y, w, h, fill=fill, stroke=color, sw=sw, r=4, dash=dash, opacity=opacity)
        if label_pos == "tl":
            lx, ly, anchor = x + 12, y + 21, "start"
        elif label_pos == "bl":
            lx, ly, anchor = x + 12, y + h - 12, "start"
        else:
            lx, ly, anchor = x + w / 2, y + 21, "middle"
        self.text(lx, ly, label, size=13, weight=700, fill=color, anchor=anchor, opacity=opacity)
        if sub:
            tw = len(label) * 13 * 0.58
            sx = lx + tw + 8 if anchor == "start" else lx
            self.text(sx, ly if anchor == "start" else ly + 17, sub, size=12, fill=MUTED,
                      anchor=anchor, font=MONO, opacity=opacity)

    def header(self, title, subtitle):
        self.text(40, 54, title, size=27, weight=700)
        self.text(40, 82, subtitle, size=15, fill=MUTED)

    def render(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
                f'width="{self.w}" height="{self.h}" role="img" aria-label="{esc(self.title)}">\n'
                f'<title>{esc(self.title)}</title>\n<defs>\n' + "\n".join(self.defs) + "\n</defs>\n"
                f'<rect width="{self.w}" height="{self.h}" fill="#FFFFFF"/>\n' + "\n".join(self.out) + "\n</svg>\n")


# -----------------------------------------------------------------------------
# Shared pieces
# -----------------------------------------------------------------------------

OK = "#1D8102"
OK_FILL = "#EEF6EA"
BAD_FILL = "#FDF3F4"


def card(s, x, y, w, h, icon, title, rows, sub=None, stroke=RULE, fill="#FFFFFF", icon_size=46):
    s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.5, r=8)
    s.icon(icon, x + 22 + icon_size / 2, y + 20 + icon_size / 2, icon_size)
    tx = x + 34 + icon_size
    s.text(tx, y + (40 if sub else 49), title, size=16, weight=700)
    if sub:
        s.text(tx, y + 60, sub, size=12, fill=MUTED)
    for i, row in enumerate(rows):
        ry = y + 100 + i * 26
        s.add(f'<circle cx="{x + 28}" cy="{ry - 5}" r="3" fill="{MUTED}"/>')
        s.text(x + 42, ry, row, size=13.5)


def stage_label(s, x, number, label, note=None):
    s.add(f'<circle cx="{x + 13}" cy="126" r="13" fill="{INK}"/>')
    s.text(x + 13, 131, str(number), size=13, weight=700, fill="#FFFFFF", anchor="middle")
    s.text(x + 36, 131, label, size=13, weight=700)
    if note:
        s.text(x + 36 + len(label) * 7.9 + 8, 131, note, size=12, fill=MUTED)


def diamond(s, cx, cy, w, h, lines, stroke=INK):
    pts = f"{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}"
    s.add(f'<polygon points="{pts}" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>')
    y0 = cy - (len(lines) - 1) * 9 + 5
    for i, line in enumerate(lines):
        s.text(cx, y0 + i * 18, line, size=14, weight=700 if i == 0 else 400,
               fill=INK if i == 0 else MUTED, anchor="middle")


def box(s, x, y, w, h, title, lines, stroke=RULE, fill="#FFFFFF", title_fill=INK):
    s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.5, r=8)
    s.text(x + 18, y + 32, title, size=15, weight=700, fill=title_fill)
    s.lines(x + 18, y + 56, lines, size=13, fill=MUTED, gap=20)


# -----------------------------------------------------------------------------
# 1. Pipeline
# -----------------------------------------------------------------------------

def pipeline():
    s = Svg(1680, 850, "CI/CD pipeline with security gates")
    s.header("Every gate runs before any credential exists",
             "Pull requests run stages 1 and 2 and stop. Pushes to main continue to AWS through short-lived OIDC credentials.")

    top, mid = 150, 425

    # trigger
    s.node("github", 86, mid, "Pull request", "or push to main", size=64)

    # stage 1: three parallel jobs
    stage_label(s, 196, 1, "VERIFY", "three jobs in parallel")
    jobs = [
        ("python", "Lint and unit tests",
         ["ruff, including bandit security rules", "pytest with a faked database", "Tests for the rollback script"]),
        ("trivy", "Gate: source scan",
         ["Secrets committed by mistake", "Vulnerable dependencies", "Dockerfile and Terraform misconfiguration"]),
        ("terraform", "Pipeline IAM tests",
         ["Who can assume each role", "What each role is allowed to do", "Mocked provider: no AWS access"]),
    ]
    for i, (icon, title, rows) in enumerate(jobs):
        card(s, 196, top + i * 190, 340, 170, icon, title, rows)
    # fan-out and fan-in
    for i in range(3):
        cy = top + 85 + i * 190
        s.arrow([(138, mid), (166, mid), (166, cy), (190, cy)], head=(i == 1) or True)
        s.arrow([(536, cy), (562, cy), (562, mid), (590, mid)], head=(i == 1))

    # stage 2
    stage_label(s, 596, 2, "BUILD AND GATE THE IMAGE")
    s.rect(596, top, 330, 550, fill="#FFFFFF", stroke=RULE, sw=1.5, r=8)
    steps = [
        ("docker", "Build", ["Base image pinned by digest", "No pip or setuptools at runtime"]),
        ("trivy", "Gate: image scan", ["Fails on HIGH or CRITICAL", "with a released fix"]),
        ("perm", "Run it like production", ["Read-only filesystem, non-root", "Must answer /healthz"]),
        ("perm", "SBOM", ["CycloneDX, kept with the run"]),
    ]
    for i, (icon, title, rows) in enumerate(steps):
        y = top + 26 + i * 132
        s.icon(icon, 596 + 48, y + 30, 46)
        s.text(596 + 88, y + 26, title, size=15, weight=700)
        s.lines(596 + 88, y + 48, rows, size=13, fill=MUTED, gap=19)
        if i < len(steps) - 1:
            s.add(f'<line x1="{596 + 20}" y1="{y + 106}" x2="{596 + 310}" y2="{y + 106}" stroke="{RULE}" stroke-width="1"/>')

    # the credential boundary
    bx = 968
    s.add(f'<line x1="{bx}" y1="104" x2="{bx}" y2="{top + 550 + 20}" stroke="{RED}" stroke-width="2" stroke-dasharray="8 6"/>')
    s.rect(bx - 150, 742, 300, 68, fill="#FFFFFF", stroke=RED, sw=1.5, r=8)
    s.text(bx, 768, "Credential boundary", size=14, weight=700, fill=RED, anchor="middle")
    s.text(bx, 790, "main branch only, after every gate", size=13, fill=INK, anchor="middle")
    s.text(bx - 172, 768, "No AWS access on this side", size=13, fill=MUTED, anchor="end")
    s.text(bx - 172, 788, "Pull requests stop here", size=13, fill=MUTED, anchor="end")
    s.text(bx + 172, 768, "Temporary credentials from OIDC", size=13, fill=MUTED)
    s.text(bx + 172, 788, "One hour, one role per job", size=13, fill=MUTED)

    # stage 3
    stage_label(s, 1010, 3, "PUBLISH")
    card(s, 1010, top, 300, 550, "ecr", "Push to Amazon ECR",
         ["Assumes the build role", "Can push to one repository", "Immutable tag: the commit SHA",
          "Returns the image digest"], sub="the image that was scanned")
    s.icon("role", 1160, top + 330, 70)
    s.text(1160, top + 392, "build role", size=14, weight=700, anchor="middle")
    s.text(1160, top + 412, "trusts refs/heads/main", size=12, fill=MUTED, anchor="middle", font=MONO)

    # stage 4
    stage_label(s, 1350, 4, "DEPLOY")
    card(s, 1350, top, 290, 550, "fargate", "Roll the ECS service",
         ["Assumes the deploy role", "Deploys by digest, not tag", "Smoke test through the ALB",
          "Rolls back if it fails"], sub="production environment")
    s.icon("role", 1495, top + 330, 70)
    s.text(1495, top + 392, "deploy role", size=14, weight=700, anchor="middle")
    s.text(1495, top + 412, "trusts environment:production", size=12, fill=MUTED, anchor="middle", font=MONO)

    s.arrow([(926, mid), (1004, mid)])
    s.arrow([(1310, mid), (1344, mid)])
    return s


# -----------------------------------------------------------------------------
# 2. Keyless authentication
# -----------------------------------------------------------------------------

def oidc():
    s = Svg(1680, 800, "Keyless authentication from GitHub Actions to AWS")
    s.header("No access keys: GitHub proves who is asking, AWS decides what they get",
             "Each job presents a signed token. A role's trust policy must match its subject exactly, or the request is refused.")

    # column frames
    s.rect(40, 120, 500, 500, fill=PANEL, stroke=RULE, sw=1, r=10)
    s.icon("actions", 70, 150, 34)
    s.text(96, 156, "GitHub Actions", size=15, weight=700)
    s.group(600, 120, 1040, 500, "AWS account", INK, sw=1.5)

    s.icon("sts", 860, 176, 54)
    s.text(898, 170, "AWS STS", size=15, weight=700)
    s.text(898, 190, "checks signature, audience and subject", size=13, fill=MUTED)

    lanes = [
        (250, "image job", "runs on the main branch", "repo:owner/name:ref:refs/heads/main",
         "Build role", ["Push to one ECR repository", "Nothing else"],
         "ecr", "Amazon ECR", "foundation/app"),
        (450, "deploy job", "runs in the production environment", "repo:owner/name:environment:production",
         "Deploy role", ["Update one ECS service", "Pass only the two task roles"],
         "fargate", "ECS service", "foundation-dev"),
    ]
    for y, job, where, sub, role, allows, icon, target, target_sub in lanes:
        # job
        s.rect(70, y - 5, 440, 150, fill="#FFFFFF", stroke=RULE, sw=1.5, r=8)
        s.text(92, y + 26, job, size=16, weight=700)
        s.text(92, y + 46, where, size=13, fill=MUTED)
        s.text(92, y + 82, "token subject", size=11, weight=700, fill=MUTED)
        s.rect(88, y + 92, 404, 34, fill=PANEL, stroke=RULE, sw=1, r=4)
        s.text(98, y + 114, sub, size=12.5, font=MONO)

        # role
        s.rect(640, y - 5, 440, 150, fill="#FFFFFF", stroke=RED, sw=1.5, r=8, dash="6 4")
        s.icon("role", 682, y + 34, 50)
        s.text(722, y + 26, role, size=16, weight=700)
        s.text(722, y + 46, "trust policy: StringEquals on that subject", size=13, fill=MUTED)
        for i, a in enumerate(allows):
            s.add(f'<circle cx="{664}" cy="{y + 89 + i * 24}" r="3" fill="{RED}"/>')
            s.text(678, y + 94 + i * 24, a, size=14)

        # target
        s.node(icon, 1440, y + 60, target, target_sub, size=70)

        s.arrow([(510, y + 70), (634, y + 70)])
        s.pill(572, y + 46, "OIDC token", color=INK)
        s.arrow([(1080, y + 70), (1396, y + 70)], color=FLOW, dash="5 5")
        s.pill(1238, y + 46, "credentials, 1 hour", color=FLOW)

    # what is absent
    by = 650
    s.text(40, by + 30, "What this removes", size=13, weight=700, fill=MUTED)
    notes = [
        ("No keys in GitHub", "There is no AWS secret in the repository settings to leak, rotate or forget."),
        ("No shared identity", "A stolen build job cannot deploy, and a deploy job cannot push images."),
        ("No way in from a fork", "A pull request or another repository gets a different subject and is refused."),
    ]
    for i, (title, text) in enumerate(notes):
        x = 40 + i * 540
        s.rect(x, by + 46, 520, 84, fill=OK_FILL, stroke=GREEN, sw=1, r=8)
        s.text(x + 18, by + 78, title, size=15, weight=700)
        s.text(x + 18, by + 104, text, size=13, fill=INK)
    return s


# -----------------------------------------------------------------------------
# 3. Deploy and rollback
# -----------------------------------------------------------------------------

def rollback():
    s = Svg(1680, 720, "Deploy and automatic rollback")
    s.header("A bad release takes itself back out",
             "Two independent checks. ECS judges whether the new tasks are healthy; the pipeline judges whether the service is right.")

    y, h = 180, 130
    box(s, 40, y, 270, h, "1  Register", ["Copy the running task definition,", "swap in the new image digest", "and version"])
    box(s, 350, y, 270, h, "2  Roll out", ["ECS starts new tasks and keeps", "100% of capacity healthy", "while it replaces the old ones"])
    cy = y + h / 2
    diamond(s, 790, cy, 250, 150, ["New tasks healthy?", "judged by ECS"])
    diamond(s, 1130, cy, 250, 150, ["Smoke test passes?", "judged by the pipeline"])
    box(s, 1340, y, 300, h, "Deployed", ["The service is serving the new", "version. The run is green and", "links to the live URL."],
        stroke=OK, fill=OK_FILL, title_fill=OK)

    s.arrow([(310, cy), (344, cy)])
    s.arrow([(620, cy), (660, cy)])
    s.arrow([(915, cy), (1000, cy)])
    s.arrow([(1255, cy), (1334, cy)])
    s.pill(957, cy - 18, "yes", color=OK)
    s.pill(1294, cy - 18, "yes", color=OK)

    fy = 430
    box(s, 640, fy, 300, 150, "ECS circuit breaker", ["ECS stops the rollout and returns", "the service to the last working", "task definition by itself.",
                                                         "The script detects this and fails."],
        stroke=RED, fill=BAD_FILL, title_fill=RED)
    box(s, 980, fy, 300, 150, "Pipeline rollback", ["/healthz, /readyz or the served", "version is wrong. The script", "redeploys the previous task",
                                                       "definition and waits for it."],
        stroke=RED, fill=BAD_FILL, title_fill=RED)
    s.arrow([(790, cy + 75), (790, fy - 6)], color=RED)
    s.arrow([(1130, cy + 75), (1130, fy - 6)], color=RED)
    s.pill(790, 372, "no", color=RED)
    s.pill(1130, 372, "no", color=RED)

    s.rect(640, 618, 640, 62, fill="#FFFFFF", stroke=RULE, sw=1.5, r=8)
    s.text(960, 645, "Either way: users stay on the previous version and the run is marked failed.", size=14, weight=700, anchor="middle")
    s.text(960, 666, "The reason is written to the run summary.", size=13, fill=MUTED, anchor="middle")
    s.arrow([(790, fy + 150), (790, 612)], color=FLOW)
    s.arrow([(1130, fy + 150), (1130, 612)], color=FLOW)

    box(s, 40, fy, 560, 150, "What the smoke test checks", ["Through the load balancer, the way a user arrives:",
                                                             "/healthz answers 200, so the process is up",
                                                             "/readyz answers 200, so it can reach the database",
                                                             "/ reports the commit that was just deployed"], fill=PANEL)
    return s


def to_png(svg_path, width, height):
    chrome = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
    if not chrome:
        return False
    png = svg_path.with_suffix(".png")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(f'<html><body style="margin:0;background:#fff">'
                        f'<img src="{svg_path.as_uri()}" width="{width}" height="{height}"></body></html>')
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        f"--user-data-dir={tmp}/profile", "--force-device-scale-factor=2",
                        f"--window-size={width},{height}", f"--screenshot={png}", page.as_uri()],
                       check=True, capture_output=True, timeout=120)
    return True


def main():
    for name, build in (("pipeline", pipeline), ("oidc", oidc), ("rollback", rollback)):
        svg = build()
        path = HERE / f"{name}.svg"
        path.write_text(svg.render())
        rendered = to_png(path, svg.w, svg.h)
        print(f"{path.name}" + (f" and {name}.png" if rendered else " (no Chrome found, PNG skipped)"))


if __name__ == "__main__":
    main()
