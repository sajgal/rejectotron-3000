#!/usr/bin/env python3
"""PROTOTYPE, throwaway. Question: what does the Rejectotron 3000 icon look like?
Run: python3 make.py   Writes one SVG and PNG per idea, and sheet.png with all of them at real sizes."""
import subprocess
from pathlib import Path
HERE = Path(__file__).resolve().parent
RED, GREEN, INK, CREAM = "#d9695f", "#5fbf7a", "#161616", "#f1e6cf"

def icon(top, bottom, body, defs=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>
<clipPath id="tile"><rect x="100" y="100" width="824" height="824" rx="186"/></clipPath>{defs}</defs>
<rect x="100" y="100" width="824" height="824" rx="186" fill="url(#bg)"/>
<g clip-path="url(#tile)">{body}</g></svg>'''

def cross(x, y, r, w, color):
    return f'<path d="M{x-r} {y-r}L{x+r} {y+r}M{x+r} {y-r}L{x-r} {y+r}" stroke="{color}" stroke-width="{w}" stroke-linecap="round" fill="none"/>'
def tick(x, y, r, w, color):
    return f'<path d="M{x-r} {y+r*.05}L{x-r*.25} {y+r*.75}L{x+r} {y-r*.7}" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
def holes(x, y, w, n, size, color):
    step = w / n
    return "".join(f'<rect x="{x+step*(i+.5)-size/2:.0f}" y="{y}" width="{size}" height="{size*.8:.0f}" rx="{size*.18:.0f}" fill="{color}"/>' for i in range(n))

# A. A tin robot. One eye says no, the other says yes.
robot = f'''
<rect x="497" y="196" width="30" height="100" fill="#8a8f94"/><circle cx="512" cy="196" r="42" fill="{RED}"/>
<rect x="196" y="450" width="70" height="170" rx="26" fill="#8a8f94"/><rect x="758" y="450" width="70" height="170" rx="26" fill="#8a8f94"/>
<rect x="246" y="284" width="532" height="500" rx="84" fill="{CREAM}"/>
<circle cx="390" cy="468" r="106" fill="{INK}"/><circle cx="634" cy="468" r="106" fill="{INK}"/>
{cross(390, 468, 42, 34, RED)}{tick(634, 468, 50, 34, GREEN)}
<rect x="330" y="640" width="364" height="84" rx="20" fill="{INK}"/>{holes(338, 660, 348, 5, 46, CREAM)}'''

# B. A claw pulls the bad frame out of a film strip.
claw = f'''
<rect x="60" y="590" width="904" height="250" fill="{INK}"/>{holes(60, 610, 904, 11, 40, "#e9b44c")}{holes(60, 788, 904, 11, 40, "#e9b44c")}
<rect x="130" y="660" width="222" height="110" rx="12" fill="{CREAM}"/><rect x="672" y="660" width="222" height="110" rx="12" fill="{CREAM}"/>
<rect x="488" y="60" width="48" height="190" fill="{INK}"/><rect x="418" y="226" width="188" height="66" rx="22" fill="{INK}"/>
<path d="M440 280L330 372L366 470M584 280L694 372L658 470" stroke="{INK}" stroke-width="42" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
<g transform="rotate(-8 512 470)"><rect x="372" y="376" width="280" height="188" rx="20" fill="{RED}" stroke="{INK}" stroke-width="22"/>{cross(512, 470, 42, 34, CREAM)}</g>'''

# C. One big red button.
button = f'''
<ellipse cx="512" cy="664" rx="318" ry="150" fill="#0c0c0c"/><ellipse cx="512" cy="636" rx="318" ry="150" fill="#5a5d61"/><ellipse cx="512" cy="622" rx="262" ry="116" fill="#232426"/>
<path d="M286 470V604A226 98 0 0 0 738 604V470Z" fill="#a8433a"/><ellipse cx="512" cy="470" rx="226" ry="112" fill="{RED}"/>
<ellipse cx="512" cy="452" rx="176" ry="76" fill="#e88a80"/>
<path d="M452 422L572 482M572 422L452 482" stroke="{CREAM}" stroke-width="34" stroke-linecap="round"/>'''

# D. Clips on a timeline. The red one drops out.
bars = f'''
<rect x="60" y="350" width="296" height="190" rx="26" fill="{GREEN}"/><rect x="668" y="350" width="296" height="190" rx="26" fill="{GREEN}"/>
<rect x="386" y="350" width="252" height="190" rx="26" fill="none" stroke="#4a4a4a" stroke-width="12" stroke-dasharray="34 24"/>
<g transform="rotate(14 520 706)"><rect x="394" y="612" width="252" height="190" rx="26" fill="{RED}"/>{cross(520, 707, 44, 34, INK)}</g>
<rect x="60" y="238" width="904" height="14" fill="#4a4a4a"/>'''

ICONS = {"A-robot": icon("#3f8f8a", "#1f5a5c", robot), "B-claw": icon("#f6cf73", "#e2a02f", claw),
         "C-button": icon("#46494d", "#1d1e20", button), "D-timeline": icon("#2b2b2b", "#111111", bars)}

# Round 2: the user chose D. Bigger shapes, no thin lines, and a tile that shows on dark backgrounds.
def drop(clip, red, mark, gap=None, edge=None, extra=""):
    """Two clips stay, the one between them falls out."""
    hole = f'<rect x="352" y="262" width="320" height="250" rx="40" fill="{gap}"/>' if gap else ""
    rim = f'<rect x="107" y="107" width="810" height="810" rx="180" fill="none" stroke="{edge}" stroke-width="14"/>' if edge else ""
    return f'''{hole}<rect x="20" y="262" width="300" height="250" rx="40" fill="{clip}"/><rect x="704" y="262" width="300" height="250" rx="40" fill="{clip}"/>{extra}
<g transform="rotate(14 512 690)"><rect x="342" y="560" width="340" height="260" rx="40" fill="{red}"/>{cross(512, 690, 62, 50, mark)}</g>{rim}'''

wave = "".join(f'<rect x="{x}" y="{452-h}" width="16" height="{h*2}" rx="8" fill="#2f7a48"/>' for x, h in
               [(130,14),(160,30),(190,20),(220,36),(250,16),(730,18),(760,34),(790,24),(820,38),(850,14)])
ROUND2 = {"D1-dark": icon("#3a3a3c", "#1c1c1e", drop(GREEN, RED, INK, "#111112", "#58585c")),
          "D2-light": icon("#fbf6ea", "#e4d9c0", drop("#3f9d5b", "#d4554a", CREAM, "#cfc3a8")),
          "D3-blue": icon("#3d4f8f", "#1f2a57", drop(CREAM, RED, CREAM, "#18214a")),
          "D4-sound": icon("#3a3a3c", "#1c1c1e", drop(GREEN, RED, INK, "#111112", "#58585c", wave))}

def sheet(ICONS, sheet_name):
    for name, svg in ICONS.items():
        (HERE / f"{name}.svg").write_text(svg)
        subprocess.run(["rsvg-convert", "-w", "1024", HERE / f"{name}.svg", "-o", HERE / f"{name}.png"], check=True)
    out, x = [], 0
    for i, name in enumerate(ICONS):
        x = i * 460
        out.append(f'<text x="{x+230}" y="50" font-family="Helvetica" font-size="30" font-weight="bold" text-anchor="middle" fill="#222">{name.replace("-", ". ")}</text>')
        out.append(f'<image href="{name}.png" x="{x+30}" y="60" width="400" height="400"/>')
        for y in (480, 640):
            px = x + 50
            for s in (128, 64, 32, 16):
                out.append(f'<image href="{name}.png" x="{px}" y="{y+75-s/2}" width="{s}" height="{s}"/>'); px += s + 28
    w = 460 * len(ICONS)
    (HERE / f"{sheet_name}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="810"><rect width="{w}" height="810" fill="#ececec"/><rect y="640" width="{w}" height="170" fill="#1e1e1e"/>{"".join(out)}</svg>')
    subprocess.run(["rsvg-convert", HERE / f"{sheet_name}.svg", "-o", HERE / f"{sheet_name}.png"], check=True)
sheet(ICONS, "sheet")
sheet(ROUND2, "sheet-2")
