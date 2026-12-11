"""Builds the low-level architecture diagrams as HTML (same look as the Figma high-level diagram)
and renders them to PNG with headless Chrome. Run: python build_diagrams.py"""
import pathlib, subprocess, sys

HERE = pathlib.Path(__file__).parent
FONTS = "../../../whatsapp_chatbot_backend/app/admin/static/fonts"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

CSS = f"""
@font-face{{font-family:'DM Sans';font-weight:400;src:url({FONTS}/dmsans-0.ttf)}}
@font-face{{font-family:'DM Sans';font-weight:500;src:url({FONTS}/dmsans-1.ttf)}}
@font-face{{font-family:'DM Sans';font-weight:700;src:url({FONTS}/dmsans-2.ttf)}}
@font-face{{font-family:'Poppins';font-weight:500;src:url({FONTS}/poppins-3.ttf)}}
@font-face{{font-family:'Poppins';font-weight:600;src:url({FONTS}/poppins-4.ttf)}}
@font-face{{font-family:'Poppins';font-weight:700;src:url({FONTS}/poppins-5.ttf)}}
:root{{--p9:#43145e;--p7:#6e2b8b;--p6:#7030b1;--p3:#b56dd3;--p1:#efe4f6;--or:#f97316;--or1:#fff1e6;--or3:#fdba74;--or9:#9a3412;
--ink:#111;--ink2:#525252;--ink3:#8a8a93;--line:#e6e6e6;--bg:#f8f8fa;--ok:#16a34a;--ok1:#e3f6ea;--ok9:#166534;--bad:#dc2626;--bad1:#fde8e8}}
*{{box-sizing:border-box}} html,body{{margin:0}}
body{{background:var(--bg);font-family:'DM Sans',sans-serif;color:var(--ink)}}
.cv{{position:relative;overflow:hidden;background:var(--bg)}}
.row{{display:flex;align-items:stretch}} .col{{display:flex;flex-direction:column}}
.card{{position:relative;background:#fff;border:2px solid var(--p3);border-radius:20px;padding:16px 18px;box-shadow:0 6px 18px rgba(0,0,0,.08)}}
.card.t{{background:var(--p1)}} .card.d{{background:var(--p9);border-color:var(--p9)}} .card.o{{background:var(--or1);border-color:var(--or3)}}
.card.g{{background:var(--ok1);border-color:#86d9a3}} .card.dash{{border-style:dashed;background:#fff}}
.ti{{font:600 27px/1.15 'Poppins';color:var(--p9)}} .ds{{font:400 21px/1.35 'DM Sans';color:var(--ink2);margin-top:6px}}
.d .ti{{color:#fff}} .d .ds{{color:#e9d7f3}} .o .ti,.o .ds{{color:var(--or9)}} .g .ti,.g .ds{{color:var(--ok9)}}
.bd{{position:absolute;left:-14px;top:-16px;width:42px;height:42px;border-radius:50%;background:var(--or);color:#fff;border:3px solid #fff;font:700 20px/36px 'Poppins';text-align:center}}
.bd.p{{background:var(--p6)}} .bd.w{{width:auto;min-width:42px;padding:0 10px;border-radius:21px}}
.tag{{display:inline-block;border-radius:999px;padding:5px 13px;font:600 18px/1.2 'DM Sans';margin:8px 6px 0 0}}
.tag.bad{{background:var(--bad1);color:var(--bad)}} .tag.ok{{background:var(--ok1);color:var(--ok9)}} .tag.pu{{background:var(--p1);color:var(--p9)}} .tag.or{{background:var(--or1);color:var(--or)}}
.lab{{display:inline-block;background:#fff;border:2px solid var(--line);border-radius:999px;padding:4px 14px;font:600 18px 'DM Sans';color:var(--ink2);white-space:nowrap}}
.lab.or{{background:var(--or1);border-color:var(--or3);color:var(--or9)}} .lab.p{{background:var(--p1);border-color:var(--p3);color:var(--p9)}}
.ar{{align-self:center;flex:none}}
.zone{{border:2.5px solid var(--p6);border-radius:28px;background:#fff;position:relative}}
.zt{{position:absolute;top:-17px;left:26px;background:var(--p6);color:#fff;border-radius:999px;padding:6px 18px;font:600 19px 'DM Sans'}}
.zt.or{{background:var(--or)}}
"""

def page(w, h, body, extra=""):
    return f"<!doctype html><meta charset=utf-8><style>{CSS}{extra}</style><div class=cv style='width:{w}px;height:{h}px'>{body}</div>"

def ar(color="#7030b1", both=False, w=44, vertical=False, dash=False):
    head = f'<path d="M{w-14} 5 L{w-2} 12 L{w-14} 19Z" fill="{color}"/>'
    tail = f'<path d="M14 5 L2 12 L14 19Z" fill="{color}"/>' if both else ""
    x1, x2 = (12 if both else 2), w - 12
    d = 'stroke-dasharray="7 6"' if dash else ""
    s = f'<svg class=ar width={w} height=24 viewBox="0 0 {w} 24"><path d="M{x1} 12 H{x2}" stroke="{color}" stroke-width=3.5 {d}/>{head}{tail}</svg>'
    if vertical:
        s = f'<div style="width:24px;height:{w}px;align-self:center;position:relative"><div style="position:absolute;left:{12-w//2}px;top:{w//2-12}px;transform:rotate(90deg)">{s}</div></div>'
    return s

def node(title, desc="", cls="", badge=None, style="", extra=""):
    b = f'<div class="bd{" p" if isinstance(badge,str) and badge.isalpha() else ""}{" w" if len(str(badge))>2 else ""}">{badge}</div>' if badge is not None else ""
    d = f'<div class=ds>{desc}</div>' if desc else ""
    return f'<div class="card {cls}" style="{style}">{b}<div class=ti>{title}</div>{d}{extra}</div>'

def tags(*items):
    return "".join(f'<span class="tag {k}">{t}</span>' for k, t in items)

OUT = {}

# ---------------------------------------------------------------- LL-0 round trip (sequence view)
def sequence():
    W, H = 1920, 1080
    cols = [("Employee", "WhatsApp app", 160), ("Cloud API", "Meta WhatsApp", 500), ("Our Backend", "FastAPI + AI agent", 870),
            ("LLM Gateway", "LiteLLM, Claude, Domo", 1230), ("MCP Server", "Outlook, Calendar, Teams", 1510), ("Microsoft 365", "Graph API", 1780)]
    wd = 235
    out = ['<svg width=1920 height=1080 style="position:absolute;left:0;top:0">']
    for _, _, x in cols:
        out.append(f'<line x1={x} y1=215 x2={x} y2=1068 stroke="#d4c3e0" stroke-width=3 stroke-dasharray="9 8"/>')
    steps = [  # (n, from, to, label, kind)  kind: f = forward, b = back
        (1, 0, 1, "Message or button tap", "f"), (2, 1, 2, "Signed webhook (HMAC)", "f"), (3, 2, 2, "Checks: limit, mask, rails", "n"),
        (4, 2, 3, "Masked prompt (egress-checked)", "f"), (5, 3, 2, "Decision: use a tool", "b"),
        (6, 2, 4, "Signed tool call + employee's token", "f"), (7, 4, 5, "Graph call, own token", "f"),
        (8, 5, 4, "Mails, events, chats", "b"), (9, 4, 2, "Tool result", "b"), (10, 2, 2, "Screen, mask, wrap", "n"),
        (11, 2, 3, "Masked tool result", "f"), (12, 3, 2, "Final answer or draft", "b"),
        (13, 2, 2, "Restore, leak check, save", "n"), (14, 2, 1, "Reply + Confirm / Cancel buttons", "b"), (15, 1, 0, "Delivered to the employee", "b")]
    y0, dy = 286, 54
    html = []
    for i, (n, a, b, label, k) in enumerate(steps):
        y = y0 + i * dy
        xa, xb = cols[a][2], cols[b][2]
        color = "#7030b1" if k == "f" else "#f97316"
        if k == "n":
            html.append(f'<div class="lab p" style="position:absolute;left:{xa+22}px;top:{y-20}px;background:#f8f8fa;border-color:#7030b1">{label}</div>')
            html.append(f'<div class="bd p" style="left:{xa-20}px;top:{y-21}px;position:absolute;background:#43145e">{n}</div>')
            continue
        d = 1 if xb > xa else -1
        x1, x2 = xa + 8 * d, xb - 8 * d
        dash = 'stroke-dasharray="9 7"' if k == "b" else ""
        out.append(f'<line x1={x1} y1={y} x2={x2-13*d} y2={y} stroke="{color}" stroke-width=3.5 {dash}/>')
        out.append(f'<path d="M{x2} {y} L{x2-14*d} {y-8} L{x2-14*d} {y+8}Z" fill="{color}"/>')
        mid = (x1 + x2) / 2
        cls = "lab or" if k == "b" else "lab p"
        html.append(f'<div class="{cls}" style="position:absolute;left:{mid}px;top:{y-34}px;transform:translateX(-50%);background:#f8f8fa">{label}</div>')
        html.append(f'<div class="bd{"" if k=="b" else " p"}" style="position:absolute;left:{x1-21 if d==1 else x1-21}px;top:{y-21}px;width:34px;height:34px;font-size:16px;line-height:28px;{"background:#f97316" if k=="b" else ""}">{n}</div>')
    out.append('</svg>')
    head = "".join(
        f'<div class="card {"d" if i==2 else "t"}" style="position:absolute;left:{x-wd//2}px;top:122px;width:{wd}px;padding:10px 12px;text-align:center"><div class=ti style="font-size:23px">{t}</div><div class=ds style="font-size:17px;margin-top:3px">{s}</div></div>'
        for i, (t, s, x) in enumerate(cols))
    title = '<div style="position:absolute;left:60px;top:26px;font:600 44px Poppins;color:#43145e">The full round trip: front to back, and back to front</div>' \
            '<div style="position:absolute;left:62px;top:84px;font:400 22px DM Sans;color:#525252"><b style="color:#7030b1">Purple</b> = going out (1 to 7) &nbsp; <b style="color:#f97316">Orange</b> = coming back (8 to 15) &nbsp; Dark circles = work done inside our backend</div>'
    call1 = ('<div class="card o" style="position:absolute;left:960px;top:226px;width:920px;padding:12px 18px"><div class=ti style="font-size:23px">Microsoft not connected yet?</div>'
             '<div class=ds style="font-size:19px;margin-top:3px">The backend sends a one-time sign-in button. The employee signs in once, and the token is saved encrypted. Then the request continues.</div></div>')
    call2 = ('<div class="card g" style="position:absolute;left:50px;top:470px;width:640px;padding:16px 20px"><div class=ti style="font-size:25px">Two safety rules</div>'
             '<div class=ds style="font-size:21px">1. The AI never calls a tool itself. It only suggests. The backend checks the suggestion and makes the call (step 6).<br><br>'
             '2. Anything that changes data (send, create, cancel) waits for the employee to tap Confirm.</div></div>')
    return page(W, H, "".join(out) + title + head + "".join(html) + call1 + call2)
OUT["ll0_round_trip"] = (1920, 1080, sequence())

# ---------------------------------------------------------------- LL-1 front door
def front_door():
    W, H = 1920, 700
    top = ('<div class=row style="position:absolute;left:50px;top:30px;width:1820px;height:160px">'
           + node("Employee", "Types a message or taps a button", "t", style="flex:1") + ar(w=90)
           + node("WhatsApp Cloud API", "Meta receives it and forwards it to us", "", style="flex:1") + ar(w=90)
           + node("Our webhook", "POST /webhook/whatsapp over HTTPS", "d", style="flex:1") + '</div>')
    top += '<div class="lab p" style="position:absolute;left:642px;top:172px;transform:translateX(-50%)">message</div><div class="lab p" style="position:absolute;left:1278px;top:172px;transform:translateX(-50%)">JSON + signature</div>'
    gates = [("Size limit", "Body over 1 MB is refused", ("bad", "413")),
             ("Signature", "HMAC-SHA256 with our app secret", ("bad", "403")),
             ("Our number", "Must be for our WhatsApp number", ("or", "ignored")),
             ("No duplicates", "Each message id is saved once", ("or", "ignored")),
             ("Rate limit", "10 messages per minute per number", ("or", "slow down")),
             ("Employee", "Registered and active in our list", ("or", "not allowed"))]
    g = "".join(node(t, d, "t", badge=i + 1, style="flex:1;margin:0 7px;padding-top:22px", extra=tags(("ok", "pass"), tg)) for i, (t, d, tg) in enumerate(gates))
    zone = f'<div class=zone style="position:absolute;left:40px;top:245px;width:1840px;height:270px"><div class=zt>6 GATES BEFORE ANY AI RUNS</div><div class=row style="padding:36px 20px 0">{g}</div></div>'
    foot = ('<div class=row style="position:absolute;left:50px;top:560px;width:1820px;height:100px">'
            + node("If a gate fails", "A short polite reply is sent. The AI is never called, so there is no cost and no risk.", "o", style="flex:1;padding:14px 18px")
            + ar(color="#16a34a", w=90)
            + node("All gates passed", "The message goes to the AI agent, which replies to Meta with 200 OK straight away.", "g", style="flex:1;padding:12px 18px") + '</div>')
    return page(W, H, top + zone + foot)
OUT["ll1_front_door"] = (1920, 700, front_door())

# ---------------------------------------------------------------- LL-2 guardrails
def guardrails():
    W, H = 1920, 700
    steps = [("Mask personal data", "Names, emails, phones, IDs, cards and secrets become placeholders", "t"),
             ("Safety rules", "Blocks \u201cignore your rules\u201d style attacks and fake system tags", "t"),
             ("Safety AI + router", "Checks for injection, abuse and off-topic. Picks Haiku or Sonnet", "t"),
             ("CONFIRM shortcut", "Confirm or Cancel is handled by our code, not by the AI", "t"),
             ("Egress check", "Last scan before the prompt leaves: secrets and cards stop the call", "o")]
    row = ""
    for i, (t, d, c) in enumerate(steps):
        row += node(t, d, c, badge=i + 1, style="flex:1;padding-top:22px")
        if i < 4: row += ar(w=40)
    row += ar(w=50) + node("LLM Gateway", "", "d", style="width:190px;display:flex;align-items:center;justify-content:center;text-align:center")
    top = f'<div class=zone style="position:absolute;left:40px;top:50px;width:1840px;height:290px"><div class=zt>INSIDE OUR BACKEND, BEFORE THE AI SEES ANYTHING</div><div class=row style="padding:42px 22px 0;height:240px">{row}</div></div>'
    ex = ('<div class=row style="position:absolute;left:40px;top:410px;width:1840px;height:170px">'
          + node("Employee writes", "\u201cEmail Priya at priya@acme.com about Friday\u201d", "t", style="flex:1;padding-top:20px")
          + ar(w=80) + node("The AI only sees", "\u201cEmail &lt;PERSON_1&gt; at &lt;EMAIL_1&gt; about Friday\u201d", "d", style="flex:1;padding-top:20px")
          + ar(w=80, color="#f97316") + node("Employee gets back", "The real name and email are put back only in the reply to the employee", "g", style="flex:1;padding-top:20px") + '</div>')
    ex += '<div class="lab" style="position:absolute;left:40px;top:372px;background:var(--p9);color:#fff;border-color:var(--p9)">EXAMPLE: HOW MASKING WORKS</div>'
    return page(W, H, top + ex)
OUT["ll2_guardrails"] = (1920, 700, guardrails())

# ---------------------------------------------------------------- LL-3 llm gateway
def gateway():
    W, H = 1920, 700
    left = ('<div class=col style="position:absolute;left:40px;top:90px;width:330px;height:400px;justify-content:center">'
            + node("Backend", "LlmClient picks the model: Sonnet for work, Haiku for simple chat", "d", style="margin-bottom:0")
            + '<div style="height:20px"></div>' + node("Egress check", "Last scan of the masked prompt", "o") + '</div>')
    ctl = [("Authentication", "Every call needs our gateway master key"), ("Rate limits", "Sonnet 100 requests and 400K tokens per minute. Haiku 200 per minute"),
           ("Load balancing", "Usage-based routing. Add a second key to double capacity"), ("Retries and timeouts", "2 retries. Sonnet waits 45 s, Haiku 20 s. No retry for a bad key"),
           ("Fallback", "If Claude still fails, Domo answers. 3 fails in a minute pauses a model for 30 s"), ("Cache and metrics", "Same masked prompt reused 5 min. Counters only, never prompts")]
    cells = "".join(node(t, d, "t", badge=i + 1, style="width:calc(33.3% - 12px);padding-top:22px;margin:0 6px 20px") for i, (t, d) in enumerate(ctl))
    mid = f'<div class=zone style="position:absolute;left:440px;top:50px;width:1010px;height:480px"><div class=zt>LITELLM GATEWAY  (port 4000)</div><div style="display:flex;flex-wrap:wrap;padding:44px 20px 0;align-content:flex-start">{cells}</div></div>'
    right = ('<div class=col style="position:absolute;left:1530px;top:50px;width:350px;height:480px;justify-content:space-between">'
             + node("Claude Sonnet", "The agent loop", "", ) + node("Claude Haiku", "Summaries and simple messages", "") + node("Domo", "Backup provider, answers if Claude fails", "dash", extra="") + '</div>')
    arrs = ar(w=70) .replace("<svg", '<svg style="position:absolute;left:372px;top:278px"', 1)
    arrs += ar(w=80).replace("<svg", '<svg style="position:absolute;left:1452px;top:278px"', 1)
    note = '<div class="lab or" style="position:absolute;left:40px;top:575px">If the gateway itself is down, the backend calls Domo directly</div>'
    return page(W, 640, left + mid + right + arrs + note)
OUT["ll3_gateway"] = (1920, 640, gateway())

# ---------------------------------------------------------------- LL-4 tools and Microsoft
def tools():
    W, H = 1920, 700
    chain = [("Backend checks", "Tool is on the allowed list, arguments fit the schema, ids are real", "t"),
             ("Sign the call", "HMAC signature: who, which tool, argument hash, 30 s expiry", "t"),
             ("MCP server", "Verifies the signature. Writes need a confirmed draft, once only", "d"),
             ("Microsoft Graph", "Runs with the employee's own token, per-user scopes only", "o")]
    row = ""
    for i, (t, d, c) in enumerate(chain):
        row += node(t, d, c, badge=i + 1, style="flex:1;padding-top:22px")
        if i < 3: row += ar(w=44, both=(i >= 1))
    top = f'<div class=zone style="position:absolute;left:40px;top:40px;width:1840px;height:235px"><div class=zt>EVERY TOOL CALL</div><div class=row style="padding:40px 22px 0;height:205px">{row}</div></div>'
    nc = [("No token yet", "Microsoft is not connected"), ("Sign-in button", "One-time link, valid 10 min"), ("Employee signs in", "OAuth with PKCE"), ("Token saved", "Encrypted (Fernet)")]
    r1 = ""
    for i, (t, d) in enumerate(nc):
        r1 += node(t, d, "t", style="flex:1;padding:12px 14px")
        if i < 3: r1 += ar(w=30, color="#f97316")
    left = f'<div class="zone" style="position:absolute;left:40px;top:335px;width:1000px;height:270px;border-color:#f97316"><div class="zt or">NOT CONNECTED? CONNECT ONCE</div><div class=row style="padding:44px 18px 0;height:210px">{r1}</div></div>'
    wr = [("Draft saved", "Expires in 10 minutes. Only colleagues as recipients"), ("Employee taps Confirm", "A button in WhatsApp"), ("Tool runs once", "Signed with the draft id")]
    r2 = ""
    for i, (t, d) in enumerate(wr):
        r2 += node(t, d, "g" if i == 2 else "t", style="flex:1;padding:12px 14px")
        if i < 2: r2 += ar(w=30, color="#16a34a")
    right = f'<div class="zone" style="position:absolute;left:1080px;top:335px;width:800px;height:270px;border-color:#16a34a"><div class="zt" style="background:#16a34a">CHANGES NEED A CONFIRM</div><div class=row style="padding:44px 18px 0;height:210px">{r2}</div></div>'
    return page(W, 640, top + left + right)
OUT["ll4_tools"] = (1920, 640, tools())

# ---------------------------------------------------------------- LL-5 the way back
def way_back():
    W, H = 1920, 700
    items = [("Microsoft Graph", "Returns the emails, events or chats", "o"), ("MCP server", "Passes the result to the backend", "t"),
             ("Backend screens", "Hidden instructions removed, data masked, wrapped as data", "t"), ("LLM gateway", "Writes the final answer, or a draft to confirm", "d"),
             ("Backend finishes", "Real values restored, leak check, saved and audited", "t"), ("WhatsApp Cloud API", "Gets the reply with buttons", "")]
    row = ""
    for i, (t, d, c) in enumerate(items):
        row += node(t, d, c, badge=["8","9","10","11-12","13","14"][i], style="flex:1;padding-top:22px")
        if i < len(items) - 1: row += ar(w=34, color="#f97316")
    row += ar(w=34, color="#f97316") + node("Employee", "Reads it on WhatsApp", "g", badge="15", style="flex:.8;padding-top:22px")
    # badge numbers 8..15 mapping keep simple: renumber
    top = f'<div class=zone style="position:absolute;left:40px;top:50px;width:1840px;height:345px;border-color:#f97316"><div class="zt or">THE WAY BACK  (steps 8 to 15)</div><div class=row style="padding:42px 20px 0;height:285px">{row}</div></div>'
    loop = ('<div class=row style="position:absolute;left:40px;top:440px;width:1840px;height:170px">'
            + node("It can loop", "If the AI needs more data, steps 4 to 11 repeat. Up to 5 tool calls per message, then it must answer.", "t", style="flex:1;padding-top:20px")
            + '<div style="width:24px"></div>' + node("Drafts, not actions", "For a change the AI only saves a draft. The employee sees the exact details and taps Confirm.", "o", style="flex:1;padding-top:20px")
            + '<div style="width:24px"></div>' + node("Always logged", "Every step is written to the audit trail: who, what, when. Never the message text.", "g", style="flex:1;padding-top:20px") + '</div>')
    return page(W, 640, top + loop)
OUT["ll5_way_back"] = (1920, 640, way_back())

if __name__ == "__main__":
    for name, (w, h, html) in OUT.items():
        f = HERE / f"{name}.html"
        f.write_text(html, encoding="utf-8")
        png = HERE.parent / "images" / f"{name}.png"
        png.parent.mkdir(exist_ok=True)
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w},{h}",
                        "--force-device-scale-factor=2", "--allow-file-access-from-files", "--virtual-time-budget=3000",
                        f"--screenshot={png}", f.as_uri()], check=True, capture_output=True)
        print("rendered", png.name)
