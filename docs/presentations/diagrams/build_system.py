"""System architecture pipeline: follows ONE example message through the whole system.
Two versions: technical (low-level deck, with sample JSON) and plain words (high-level deck).
Run: python build_system.py"""
import pathlib, subprocess
from build_diagrams import page, CSS, CHROME, HERE

EXTRA = """
.pc{position:absolute;display:flex;flex-direction:column}
.pc .bd{left:-12px;top:-16px}
.pc .ti{font-size:var(--tfs)} .pc .ds{font-size:var(--bfs);margin-top:7px;line-height:1.32}
.bub{margin-top:10px;border-radius:14px;padding:10px 14px;font:500 var(--sfs)/1.3 'DM Sans';color:#14301c;background:#d9f7c8;border:1.5px solid #b6e59c}
.bub.re{background:#fff;border-color:var(--line);color:#222}
.code{margin-top:10px;border-radius:10px;padding:9px 11px;font:500 var(--cfs)/1.34 Consolas,'Courier New',monospace;background:#241038;color:#f3e8ff;white-space:pre-wrap;word-break:break-word}
.code b{color:#ffb86b;font-weight:500}
.btns{display:flex;gap:8px;margin-top:8px}.btns span{flex:1;text-align:center;border-radius:8px;padding:5px 0;font:700 var(--cfs) 'DM Sans';background:var(--p1);color:var(--p9)}
.btns span.c{background:var(--ok);color:#fff}
.sec{margin-top:auto;padding-top:8px}
.sec .tag{font-size:var(--tagfs);margin:5px 5px 0 0}
.shield{font:700 var(--tagfs) 'DM Sans';color:var(--ok9);letter-spacing:.04em;text-transform:uppercase}
"""

def card(c, x, y, w, h):
    cls = c.get("cls", "")
    snippet = ""
    k = c.get("kind")
    if k == "bubble": snippet = f'<div class=bub>{c["snip"]}</div>'
    elif k == "reply": snippet = f'<div class="bub re">{c["snip"]}</div><div class=btns><span class=c>Confirm</span><span>Cancel</span></div>'
    elif k == "done": snippet = f'<div class="bub re">{c["snip"]}</div>'
    elif k == "code": snippet = f'<div class=code>{c["snip"]}</div>'
    chips = "".join(f'<span class="tag ok">{t}</span>' for t in c.get("chips", []))
    sec = f'<div class=sec><div class=shield>Security</div>{chips}</div>' if chips else ""
    return (f'<div class="card pc {cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
            f'<div class="bd">{c["n"]}</div><div class=ti>{c["title"]}</div><div class=ds>{c["body"]}</div>{snippet}{sec}</div>')

def pipeline(cards, per_row, cw, gap, x0, y1, h1, y2, h2, fs, arrow_dy):
    out, svg = [], []
    pos = []
    for i, c in enumerate(cards):
        r, col = divmod(i, per_row)
        x = x0 + col * (cw + gap); y, h = (y1, h1) if r == 0 else (y2, h2)
        pos.append((x, y, h)); out.append(card(c, x, y, cw, h))
    def head(x, y, dx, dy, color):
        return f'<polygon points="{x},{y} {x-dx*14-dy*8},{y-dy*14+dx*8} {x-dx*14+dy*8},{y-dy*14-dx*8}" fill="{color}"/>'
    for i in range(len(cards) - 1):
        (x, y, h), (x2, y2_, h2_) = pos[i], pos[i + 1]
        col = "#7030b1"
        if (i + 1) % per_row:  # same row
            ay = y + arrow_dy
            svg.append(f'<line x1={x+cw+4} y1={ay} x2={x2-16} y2={ay} stroke="{col}" stroke-width="4"/>' + head(x2 - 3, ay, 1, 0, col))
        else:  # wrap to next row: down, left, down
            xs, xe = x + cw / 2, x2 + cw / 2; ym = y + h + (y2_ - (y + h)) / 2
            svg.append(f'<path d="M{xs} {y+h+3} V{ym} H{xe} V{y2_-17}" stroke="{col}" stroke-width="4" fill="none" stroke-linejoin="round"/>' + head(xe, y2_ - 3, 0, 1, col))
    return f'<svg width=1920 height=1080 style="position:absolute;left:0;top:0">{"".join(svg)}</svg>' + "".join(out)

def vars_(t, b, s, c, tag):
    return f"<style>{EXTRA}.cv{{--tfs:{t}px;--bfs:{b}px;--sfs:{s}px;--cfs:{c}px;--tagfs:{tag}px}}</style>"

# ---------------------------------------------------------------- LOW LEVEL (technical, with JSON)
LOW = [
 dict(n=1, title="Employee on WhatsApp", body="The employee types a normal message.", kind="bubble", snip="Schedule the meeting with Akash by today 5 PM", chips=["Encrypted end to end by WhatsApp"], cls="t"),
 dict(n=2, title="WhatsApp Cloud API (Meta)", body="Meta decrypts the message to read it, then forwards it to our webhook.", kind="code", snip="POST /webhook/whatsapp\nHost: our-backend (HTTPS)", chips=["TLS in transit"]),
 dict(n=3, title="Our backend: the door", body="It arrives as JSON (trimmed here) with a signature header.", kind="code",
      snip='X-Hub-Signature-256:\n <b>sha256=9f2c…</b>\n{"messages":[{\n "from":"9198…10",\n "id":"wamid.HBg…",\n "type":"text",\n "text":{"body":"Schedule the\n  meeting with Akash\n  by today 5 PM"}}]}',
      chips=["Signature (HMAC)", "Registered employee", "Rate limit"]),
 dict(n=4, title="Mask personal data", body="Names, emails and phones become placeholders.", kind="bubble", snip="Schedule the meeting with &lt;PERSON_1&gt; by today 5 PM", chips=["Egress scan before it leaves"], cls="t"),
 dict(n=5, title="LLM gateway to Claude", body="The AI sees only masked text. It answers in JSON: use a tool.", kind="code",
      snip='{"action":"tool",\n "tool":"find_employee",\n "arguments":{"name":"&lt;PERSON_1&gt;"}}', chips=["Gateway key", "Limits", "Fallback"]),
 dict(n=6, title="Swap back, run the tool", body="Backend puts the real name back and finds Akash in the company directory.", kind="code",
      snip='&lt;PERSON_1&gt;  →  <b>Akash</b>\nakash@company.com  (colleague)', chips=["Allowed tools only", "Colleagues only"]),
 dict(n=7, title="Mask the result", body="The result is masked again, then the AI prepares the meeting.", kind="code",
      snip='{"tool":"propose_calendar_event",\n "arguments":{"subject":"Meeting with\n  &lt;PERSON_1&gt;",\n  "start":"2026-12-07T17:00",\n  "attendees":["&lt;EMAIL_1&gt;"]}}', chips=["Masked again"]),
 dict(n=8, title="Output guardrails, swap values", body="Reply is checked for leaks, real values are restored, a draft is saved.", kind="reply",
      snip="Please review this event:<br><b>Meeting with Akash</b><br>Today 17:00 - 17:30<br>Invite: Akash", chips=["Leak check", "Draft valid 10 min"]),
 dict(n=9, title="Confirm, then MCP server", body="The employee taps Confirm. Backend signs the call with the employee&rsquo;s own token. Not connected? A sign-in link comes first.", kind="code",
      snip='tool: create_event\nX-MCP-Signature: <b>HMAC</b>\nexpires: 30 s · once only', chips=["Signed call", "Own token"]),
 dict(n=10, title="Microsoft 365 and the reply", body="Graph creates the meeting and invites Akash. The reply goes back through WhatsApp.", kind="done",
      snip="Done. <b>Meeting with Akash</b> is on your calendar for Mon 07 Dec, 17:00.", chips=["Audit log"], cls="g"),
]
def low():
    head = ('<div style="position:absolute;left:50px;top:20px;font:600 38px Poppins;color:#43145e">System architecture: follow one message from start to finish</div>'
            '<div style="position:absolute;left:52px;top:72px;font:400 22px \'DM Sans\';color:#525252">Example: the employee sends <b style="color:#43145e">&ldquo;Schedule the meeting with Akash by today 5 PM&rdquo;</b> &nbsp; Read left to right, then top to bottom.'
            '</div>')
    body = pipeline(LOW, 5, 330, 42, 51, 126, 452, 646, 410, 0, 62)
    return page(1920, 1080, head + vars_(25, 18.5, 18, 15, 14.5) + body)

# ---------------------------------------------------------------- HIGH LEVEL (plain words)
HIGH = [
 dict(n=1, title="Employee sends a message", body="Just like chatting with a colleague. WhatsApp scrambles (encrypts) it on the way.", kind="bubble", snip="Schedule the meeting with Akash by today 5 PM", chips=["Encrypted by WhatsApp"], cls="t"),
 dict(n=2, title="WhatsApp passes it to us", body="Meta unscrambles the message to read it, then hands it to our system over a secure link.", chips=["Secure connection"]),
 dict(n=3, title="We check who is calling", body="Is it really from WhatsApp? Is the sender a registered employee? Are they sending too fast? If not, we stop here.", chips=["Signed by WhatsApp", "Registered staff only"]),
 dict(n=4, title="We hide personal details", body="Real names, emails and numbers are swapped for labels before the AI sees anything.", kind="bubble", snip="Schedule the meeting with &lt;PERSON_1&gt; by today 5 PM", chips=["AI never sees real names"], cls="t"),
 dict(n=5, title="The AI understands", body="It works out the plan: find Akash, then prepare a 5 PM meeting. It can only ask for tools we have approved.", chips=["Approved tools only"]),
 dict(n=6, title="Tools do the work", body="The real name goes back in only here, to find Akash and prepare the meeting. First time? The employee signs in to Microsoft once.", chips=["Employee&rsquo;s own login"]),
 dict(n=7, title="We check the answer", body="Results are hidden again before the AI reads them. The final reply is checked for leaks, then real names are put back.", chips=["Nothing leaks out"]),
 dict(n=8, title="Employee confirms", body="The meeting is created only after the employee taps Confirm.", kind="reply", snip="<b>Meeting with Akash</b><br>Today, 5:00 PM", chips=["You stay in control"], cls="g"),
]
def high():
    body = pipeline(HIGH, 4, 425, 53, 30, 30, 400, 480, 400, 0, 56)
    return page(1920, 900, vars_(32, 25, 24, 20, 19) + body)

if __name__ == "__main__":
    for name, (w, h, html) in {"sys_low": (1920, 1080, low()), "sys_high": (1920, 900, high())}.items():
        f = HERE / f"{name}.html"; f.write_text(html, encoding="utf-8")
        png = HERE.parent / "images" / f"{name}.png"
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w},{h}", "--force-device-scale-factor=2",
                        "--allow-file-access-from-files", "--virtual-time-budget=3000", f"--screenshot={png}", f.as_uri()], check=True, capture_output=True)
        print("rendered", png.name)
