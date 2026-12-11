"""Builds the two client decks (high level, low level) with python-pptx. Run: python build_decks.py"""
import pathlib, copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from lxml import etree
from PIL import Image

HERE = pathlib.Path(__file__).parent
IMG = HERE / "images"
P9, P7, P6, P3, P1 = (RGBColor.from_string(x) for x in ("43145E", "6E2B8B", "7030B1", "B56DD3", "EFE4F6"))
OR, OR1, OR9 = RGBColor.from_string("F97316"), RGBColor.from_string("FFF1E6"), RGBColor.from_string("9A3412")
OK1, OK9, OK = RGBColor.from_string("E3F6EA"), RGBColor.from_string("166534"), RGBColor.from_string("16A34A")
INK, INK2, BG, WHITE, LINE = (RGBColor.from_string(x) for x in ("111111", "525252", "F8F8FA", "FFFFFF", "E6E6E6"))
HEAD, BODY = "Segoe UI Semibold", "Segoe UI"

def new_prs():
    prs = Presentation(); prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5); return prs

def blank(prs, bg=BG):
    s = prs.slides.add_slide(prs.slide_layouts[6]); f = s.background.fill; f.solid(); f.fore_color.rgb = bg; return s

def box(slide, x, y, w, h, fill=WHITE, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08, lw=1.25):
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None: sh.fill.background()
    else: sh.fill.solid(); sh.fill.fore_color.rgb = fill
    if line is None: sh.line.fill.background()
    else: sh.line.color.rgb = line; sh.line.width = Pt(lw)
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE: sh.adjustments[0] = radius
    sh.shadow.inherit = False
    return sh

def text(shape_or_slide, runs, x=None, y=None, w=None, h=None, size=14, color=INK, bold=False, font=BODY, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, margin=0.0, spacing=None):
    """runs: str or list of paragraphs; a paragraph is str or list of (text, {opts})."""
    if x is not None:
        tb = shape_or_slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)); sh = tb
    else:
        sh = shape_or_slide
    tf = sh.text_frame; tf.word_wrap = True; tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(margin); tf.margin_top = tf.margin_bottom = Inches(margin * 0.6)
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if spacing: p.space_after = Pt(spacing)
        for seg in ([(para, {})] if isinstance(para, str) else para):
            t, o = seg if isinstance(seg, tuple) else (seg, {})
            r = p.add_run(); r.text = t; f = r.font
            f.name = o.get("font", HEAD if o.get("bold", bold) else BODY); f.size = Pt(o.get("size", size)); f.bold = False
            f.color.rgb = o.get("color", color)
    return sh

def title_bar(slide, title, kicker=None):
    if kicker:
        text(slide, kicker, 0.5, 0.22, 8, 0.3, size=12, color=OR, font=HEAD)
    text(slide, title, 0.5, 0.45 if kicker else 0.3, 12.3, 0.6, size=28, color=P9, font=HEAD)

def picture(slide, name, x, y, w=None, h=None, border=True):
    path = IMG / name; iw, ih = Image.open(path).size
    if w and not h: h = w * ih / iw
    if h and not w: w = h * iw / ih
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    if border: pic.line.color.rgb = LINE; pic.line.width = Pt(1)
    return pic, w, h

def title_slide(prs, kicker, title, subtitle):
    s = blank(prs, P9)
    for (x, y, d, c) in [(9.2, -1.6, 6.0, P7), (10.9, 3.9, 4.6, P6), (-1.3, 5.4, 3.4, P7)]:
        c_ = box(s, x, y, d, d, fill=c, shape=MSO_SHAPE.OVAL)
        c_.fill.fore_color.rgb = c
    plate = box(s, 0.45, 0.4, 3.55, 1.0, fill=WHITE, radius=0.18)
    picture(s, "gwc_logo.png", 0.65, 0.52, w=3.15, border=False)
    box(s, 0.9, 2.15, 0.12, 2.1, fill=OR, shape=MSO_SHAPE.RECTANGLE)
    text(s, kicker, 1.25, 2.1, 9, 0.4, size=16, color=RGBColor.from_string("E9D7F3"), font=HEAD)
    text(s, title, 1.25, 2.5, 10, 1.3, size=46, color=WHITE, font=HEAD)
    text(s, subtitle, 1.25, 3.85, 8.5, 0.9, size=20, color=RGBColor.from_string("E9D7F3"))
    return s

def panel(slide, x, y, w, h, heading, bullets, fill, edge, hcolor, tcolor):
    c = box(slide, x, y, w, h, fill=fill, line=edge, radius=0.06)
    text(slide, heading, x + 0.25, y + 0.12, w - 0.5, 0.35, size=15, color=hcolor, font=HEAD)
    tb = text(slide, bullets, x + 0.25, y + 0.5, w - 0.5, h - 0.55, size=12, color=tcolor, spacing=3)
    for para in tb.text_frame.paragraphs:
        pPr = para._p.get_or_add_pPr(); pPr.set("marL", "171450"); pPr.set("indent", "-171450")
        bu = etree.SubElement(pPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}buChar"); bu.set("char", chr(8226))

def stage_slide(prs, kicker, title, img, pass_items, protect_items):
    s = blank(prs); title_bar(s, title, kicker)
    iw, ih = Image.open(IMG / img).size
    w = 12.33; h = w * ih / iw
    if h > 4.2: h = 4.2; w = h * iw / ih
    pic, w, h = picture(s, img, (13.333 - w) / 2, 1.15, w=w)
    y = 1.15 + h + 0.15
    ph = 7.35 - y
    panel(s, 0.5, y, 6.05, ph, "What we pass", pass_items, P1, P3, P9, INK2)
    panel(s, 6.78, y, 6.05, ph, "How we protect it", protect_items, OK1, RGBColor.from_string("86D9A3"), OK9, RGBColor.from_string("14532D"))
    return s

# ====================================================================== HIGH LEVEL DECK
def info_card(s, x, y, w, h, heading, bullets, fill, edge, hcolor, tcolor, size=13.5):
    box(s, x, y, w, h, fill=fill, line=edge, radius=0.05, lw=1.5)
    text(s, heading, x + 0.3, y + 0.18, w - 0.6, 0.45, size=19, color=hcolor, font=HEAD)
    tb = text(s, bullets, x + 0.3, y + 0.8, w - 0.6, h - 0.9, size=size, color=tcolor, spacing=7)
    for para in tb.text_frame.paragraphs:
        pPr = para._p.get_or_add_pPr(); pPr.set("marL", "200000"); pPr.set("indent", "-200000")
        bu = etree.SubElement(pPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}buChar"); bu.set("char", chr(8226))

def high_level():
    prs = new_prs()
    title_slide(prs, "HIGH-LEVEL ARCHITECTURE", "WhatsApp AI Chief of Staff", "Ask on WhatsApp. Get your mail, calendar and Teams handled, safely.")
    # crop the Figma header band so the slide title is the only title
    im = Image.open(IMG / "hl_architecture_figma.png"); w, h = im.size
    im.crop((0, int(h * 0.15), w, h)).save(IMG / "hl_architecture_figma_crop.png")
    s = blank(prs); title_bar(s, "The big picture")
    picture(s, "hl_architecture_figma_crop.png", 0.5, 1.15, w=12.33)

    s = blank(prs); title_bar(s, "Follow one message from start to finish", "SYSTEM ARCHITECTURE")
    text(s, [[("Example: ", {"bold": True, "color": P6}), ("\u201cSchedule the meeting with Akash by today 5 PM\u201d", {"bold": True, "color": P9})]], 0.5, 1.05, 12.3, 0.35, size=15, color=INK2)
    picture(s, "sys_high.png", 0.5, 1.5, w=12.33)

    parts = [
      ("1", "Employee", OR, ["Messages the company WhatsApp number in everyday words",
                             "Can also tap buttons: Confirm, Cancel or Sign in",
                             "Gets the answer in the same chat, with no new app to learn"]),
      ("2", "WhatsApp Cloud API", OR, ["Meta\u2019s official business link for WhatsApp",
                             "Passes each message to us securely, with a signature proving it came from WhatsApp",
                             "Carries our replies, buttons and small progress icons back to the employee"]),
      ("3", "Security Gate", OR, ["Checks the message really came from WhatsApp",
                             "Lets in only registered, active employees",
                             "Limits how many messages one person can send each minute",
                             "Ignores repeated or oversized messages"]),
      ("4", "Safety Guardrails", OR, ["Hides names, emails, phone numbers and IDs before the AI sees the message",
                             "Blocks attempts to trick the AI or change its rules",
                             "Politely refuses off-topic or abusive requests",
                             "Checks every reply for leaks before it is sent"]),
      ("5", "AI Agent", OR, ["Understands what the employee wants and picks the right tool",
                             "Reads their own mail, calendar and Teams chats",
                             "Prepares emails and meetings as drafts, and never sends on its own",
                             "Remembers the recent chat, so follow-up questions work"]),
      ("6", "LLM Gateway", OR, ["One safe door to the AI models (Claude), with a backup model if one fails",
                             "Keeps usage within set limits and retries automatically",
                             "Shares the load across models",
                             "Records usage numbers, never the messages themselves"]),
      ("7", "Tool Server (MCP)", OR, ["Does the real work in Outlook, Calendar and Teams",
                             "Uses each employee\u2019s own Microsoft login, never a shared one",
                             "Accepts requests only from our system, each one signed and valid for seconds",
                             "Makes changes only after the employee confirms"]),
      ("8", "Database", P6, ["Remembers the recent chat, so conversations flow",
                             "Holds drafts waiting for Confirm, which expire after 10 minutes",
                             "Keeps the audit trail: what happened, when and for whom",
                             "Stores Microsoft sign-in details in encrypted form"]),
      ("9", "Admin Dashboard", P6, ["Shows live health and uptime of every part",
                             "Tracks messages, success rate and response time",
                             "Manages employees: add, switch off or import a list",
                             "Shows the activity log and AI usage, behind a sign-in"]),
      ("10", "Confirm first", OK, ["Every change (email, meeting, Teams post) appears as a draft first",
                             "The employee sees the exact details and taps Confirm or Cancel",
                             "Each draft expires after 10 minutes and can run only once",
                             "Only colleagues in the company directory can be invited or emailed"]),
    ]
    for page, (label, chunk) in enumerate([("1 of 2", parts[:5]), ("2 of 2", parts[5:])]):
        s = blank(prs); title_bar(s, "What each part does  (" + label + ")", "THE PARTS OF THE SYSTEM")
        for i, (n, t, colr, pts) in enumerate(chunk):
            y = 1.25 + i * 1.2
            box(s, 0.5, y, 12.33, 1.08, fill=WHITE, line=LINE, radius=0.08)
            b_ = box(s, 0.7, y + 0.26, 0.56, 0.56, fill=colr, shape=MSO_SHAPE.OVAL)
            text(b_, n, size=14, color=WHITE, font=HEAD, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
            text(s, t, 1.45, y + 0.1, 2.3, 0.88, size=16, color=P9, font=HEAD, anchor=MSO_ANCHOR.MIDDLE)
            box(s, 3.8, y + 0.15, 0.02, 0.78, fill=LINE, shape=MSO_SHAPE.RECTANGLE)
            half = (len(pts) + 1) // 2
            for k, grp in enumerate((pts[:half], pts[half:])):
                if not grp: continue
                tb = text(s, grp, 4.0 + k * 4.45, y + 0.08, 4.3, 0.94, size=11.5, color=INK2, spacing=2, anchor=MSO_ANCHOR.MIDDLE)
                for para in tb.text_frame.paragraphs:
                    pPr = para._p.get_or_add_pPr(); pPr.set("marL", "150000"); pPr.set("indent", "-150000")
                    bu = etree.SubElement(pPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}buChar"); bu.set("char", chr(8226))
    prs.save(HERE / "High-Level Architecture v3.pptx")

# ====================================================================== LOW LEVEL DECK
NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main"}

def add_timing(slide, steps):
    """steps: list of click steps; each step = list of (shape_id, kind) with kind fade | wipe-left/right/up/down."""
    P = "http://schemas.openxmlformats.org/presentationml/2006/main"
    wipe = {"wipe-left": (8, "wipe(left)"), "wipe-right": (2, "wipe(right)"), "wipe-up": (1, "wipe(up)"), "wipe-down": (4, "wipe(down)")}
    nid = [2]
    def n():
        nid[0] += 1; return nid[0]
    xml = [f'<p:timing xmlns:p="{P}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
           '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>']
    for step in steps:
        xml.append(f'<p:par><p:cTn id="{n()}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
                   f'<p:par><p:cTn id="{n()}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>')
        for j, (spid, kind) in enumerate(step):
            node = "clickEffect" if j == 0 else "withEffect"
            if kind == "fade": preset, sub, flt = 10, 0, "fade"
            else: preset, (sub, flt) = 22, wipe[kind]
            xml.append(
                f'<p:par><p:cTn id="{n()}" presetID="{preset}" presetClass="entr" presetSubtype="{sub}" fill="hold" nodeType="{node}">'
                f'<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
                f'<p:set><p:cBhvr><p:cTn id="{n()}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
                f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>'
                f'<p:to><p:strVal val="visible"/></p:to></p:set>'
                f'<p:animEffect transition="in" filter="{flt}"><p:cBhvr><p:cTn id="{n()}" dur="600"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
                f'</p:childTnLst></p:cTn></p:par>')
        xml.append('</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>')
    xml.append('</p:childTnLst></p:cTn><p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
               '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>')
    el = etree.fromstring("".join(xml))
    sld = slide._element
    for old in sld.findall("p:timing", NS): sld.remove(old)
    ext = sld.find("p:extLst", NS)
    if ext is not None: ext.addprevious(el)
    else: sld.append(el)

def animation_slide(prs):
    s = blank(prs); title_bar(s, "Watch one message travel", "ANIMATION  \u00B7  CLICK TO PLAY EACH STEP")
    text(s, [[("Purple", {"bold": True, "color": P6}), (" = going out    ", {}), ("Orange", {"bold": True, "color": OR}), (" = coming back", {})]], 8.6, 0.5, 4.3, 0.35, size=13, color=INK2, align=PP_ALIGN.RIGHT)
    nw, nh, gap, x0, y0 = 1.9, 1.0, 0.8, 0.32, 1.75
    X = [x0 + i * (nw + gap) for i in range(5)]
    def node(i, t, sub, fill, line, tc, sc, x=None, y=y0):
        b = box(s, X[i] if x is None else x, y, nw, nh, fill=fill, line=line, radius=0.12, lw=1.5)
        text(b, [[(t, {"bold": True, "size": 15, "color": tc})], [(sub, {"size": 10.5, "color": sc})]], align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margin=0.06)
        return b
    node(0, "Employee", "WhatsApp app", P1, P3, P9, INK2)
    node(1, "Cloud API", "Meta WhatsApp", WHITE, P3, P9, INK2)
    node(2, "Our Backend", "Security + AI agent", P9, P9, WHITE, RGBColor.from_string("E9D7F3"))
    node(3, "MCP Server", "Outlook, Calendar, Teams", WHITE, P3, P9, INK2)
    node(4, "Microsoft 365", "Graph API", OR1, RGBColor.from_string("FDBA74"), OR9, OR9)
    llm_y = 3.3
    node(2, "LLM Gateway", "Claude, Haiku, Domo", WHITE, P3, P9, INK2, y=llm_y)
    cy = y0 + nh / 2
    def arrow(shape, x, y, w, h, color):
        a = box(s, x, y, w, h, fill=color, shape=shape); return a
    aw = gap - 0.2
    def hfwd(i): return arrow(MSO_SHAPE.RIGHT_ARROW, X[i] + nw + 0.1, cy - 0.33, aw, 0.28, P6)
    def hret(i): return arrow(MSO_SHAPE.LEFT_ARROW, X[i] + nw + 0.1, cy + 0.07, aw, 0.28, OR)
    cx = X[2] + nw / 2; vy = y0 + nh + 0.08; vh = llm_y - vy - 0.08
    def vdown(dx): return arrow(MSO_SHAPE.DOWN_ARROW, cx + dx, vy, 0.28, vh, P6)
    def vup(dx): return arrow(MSO_SHAPE.UP_ARROW, cx + dx, vy, 0.28, vh, OR)
    a1, a2 = hfwd(0), hfwd(1)
    chip = box(s, X[2] + 0.1, y0 - 0.5, nw - 0.2, 0.36, fill=OK1, line=RGBColor.from_string("86D9A3"), radius=0.5)
    text(chip, "Security checks", size=11.5, color=OK9, font=HEAD, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    d1, u1 = vdown(-0.72), vup(-0.38)
    f6, f7 = hfwd(2), hfwd(3)
    r8a, r8b = hret(3), hret(2)
    d2, u2 = vdown(0.1), vup(0.44)
    r10a, r10b = hret(1), hret(0)
    caps = [("Employee sends a message on WhatsApp.", "f"), ("Cloud API passes it to our backend, with a signature.", "f"),
            ("Backend checks it: signature, rate limit, hides personal data.", "f"), ("Backend asks the LLM what to do (masked text only).", "f"),
            ("The LLM answers: \u201cI need the calendar.\u201d", "b"), ("Backend calls the MCP server with a signed call.", "f"),
            ("MCP asks Microsoft, using the employee\u2019s own login.", "f"), ("Microsoft returns the data, and MCP hands it to the backend.", "b"),
            ("Backend gives it to the LLM, which writes the final answer.", "f"), ("Backend restores real names and sends the reply to WhatsApp.", "b")]
    cap_shapes, num_shapes = [], []
    for i, (t, k) in enumerate(caps):
        col, r = divmod(i, 5); x = 0.5 + col * 6.25; y = 4.75 + r * 0.5
        bc = OR if k == "b" else P6
        c = box(s, x, y, 6.0, 0.42, fill=(OR1 if k == "b" else P1), line=None, radius=0.3)
        text(c, t, size=12.5, color=(OR9 if k == "b" else P9), anchor=MSO_ANCHOR.MIDDLE, margin=0.55)
        n = box(s, x + 0.07, y + 0.05, 0.32, 0.32, fill=bc, shape=MSO_SHAPE.OVAL)
        text(n, str(i + 1), size=11, color=WHITE, font=HEAD, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        cap_shapes.append(c); num_shapes.append(n)
    id_ = lambda sh: sh.shape_id
    step_defs = [
        [(a1, "wipe-left")], [(a2, "wipe-left")], [(chip, "fade")], [(d1, "wipe-down")], [(u1, "wipe-up")],
        [(f6, "wipe-left")], [(f7, "wipe-left")], [(r8a, "wipe-right"), (r8b, "wipe-right")], [(d2, "wipe-down"), (u2, "wipe-up")],
        [(r10a, "wipe-right"), (r10b, "wipe-right")]]
    # the last step also returns from the backend to Cloud API: that arrow sits between node 1 and 2
    r10c = hret(1)  # C <- B
    steps = []
    for i, items in enumerate(step_defs):
        lst = [(id_(cap_shapes[i]), "fade"), (id_(num_shapes[i]), "fade")] + [(id_(sh), k) for sh, k in items]
        steps.append(lst)
    # fix step 10: arrows Backend->Cloud (between nodes 1 and 2) and Cloud->Employee (between nodes 0 and 1)
    steps[9] = [(id_(cap_shapes[9]), "fade"), (id_(num_shapes[9]), "fade"), (id_(r10c), "wipe-right"), (id_(r10b), "wipe-right")]
    # r10a/r10b duplicates were drawn as extra shapes; make the visible ones the animated ones and drop the unused
    for sh in (r10a,):
        sh._element.getparent().remove(sh._element)
    add_timing(s, steps)
    return s

def future_slide(prs):
    s = blank(prs); title_bar(s, "What we will improve next", "FUTURE ENHANCEMENTS")
    cols = [("Stronger security", P1, P3, P9, INK2,
             ["Encrypt chat history and saved drafts in the database (today only Microsoft sign-in tokens are encrypted)",
              "Automatic clean-up: old chats and drafts are deleted on a schedule",
              "A protective gateway in front of the webhook, so only WhatsApp traffic gets in",
              "Move every safety check from \u201cwatch\u201d to \u201cblock\u201d, and make the tool server reject any unsigned call",
              "Easy rotation of encryption keys"]),
            ("Faster and bigger", OR1, RGBColor.from_string("FDBA74"), OR9, RGBColor.from_string("7C2D12"),
             ["Serve many more people at once. Today about 15 messages can be in flight, limited by the database connections",
              "Add a second AI key or region, so the gateway shares the load",
              "A shared cache between gateway copies",
              "Alerts built on the health and gateway numbers we already collect"]),
            ("New abilities", OK1, RGBColor.from_string("86D9A3"), OK9, RGBColor.from_string("14532D"),
             ["Power BI reports from WhatsApp (settings for it already exist)",
              "More actions in Outlook, Calendar and Teams, each with the same Confirm step",
              "A second personal-data check at the gateway, as an extra safety net",
              "More admin views: costs, usage per team and exports"])]
    for i, (h, f, e, hc, tc, items) in enumerate(cols):
        info_card(s, 0.5 + i * 4.19, 1.3, 4.0, 5.7, h, items, f, e, hc, tc, size=12.5)
    return s

def low_level():
    prs = new_prs()
    title_slide(prs, "LOW-LEVEL ARCHITECTURE", "WhatsApp AI Chief of Staff", "Inside the backend, step by step: what passes between each part, and how every connection is protected")
    s = blank(prs, WHITE); picture(s, "sys_low.png", 0, 0, w=13.333, border=False)

    stage_slide(prs, "STEP 1  \u00B7  FRONT DOOR", "WhatsApp to our backend", "ll1_front_door.png",
        ["The employee\u2019s message text, or the button they tapped",
         "Their phone number and a unique message id",
         "Sent by WhatsApp as JSON over HTTPS, with a signature in the header"],
        ["The signature (HMAC-SHA256) proves the call really came from Meta",
         "Too big, wrong number or repeated messages are dropped",
         "Maximum 10 messages a minute for each phone number",
         "Only registered, active employees get an answer"])

    stage_slide(prs, "STEP 2  \u00B7  SAFETY CHECKS", "Inside the backend, before the AI", "ll2_guardrails.png",
        ["The message with names, emails, phones and IDs swapped for placeholders",
         "Recent chat history (also masked) and the tools this employee may use",
         "Nothing else: no tokens, no real personal data"],
        ["Personal data is masked first. Real values stay on our server",
         "Rule checks block \u201cignore your rules\u201d style attacks. AI safety models add a second check",
         "Off-topic or abusive messages get a polite refusal",
         "A final scan stops secrets and card numbers from leaving"])

    stage_slide(prs, "STEP 3  \u00B7  LLM GATEWAY", "Backend to the LLM", "ll3_gateway.png",
        ["One masked prompt: the instructions, chat summary, the question, tool results so far",
         "A model choice: Sonnet for work, Haiku for simple chat",
         "Back comes one decision: an answer, or \u201cuse this tool\u201d"],
        ["Every call needs the gateway key. Each model has its own rate limit",
         "Time limits and 2 retries. A failing model is paused for 30 seconds",
         "If Claude fails, the backup model (Domo) answers automatically",
         "Prompts and answers are never written to logs"])

    stage_slide(prs, "STEP 4  \u00B7  TOOLS AND MICROSOFT 365", "Backend to the MCP server and Microsoft", "ll4_tools.png",
        ["The tool name and details, for example \u201clist unread emails\u201d",
         "The employee\u2019s own Microsoft token",
         "A signed header: who, which tool, a hash of the details, a 30-second expiry"],
        ["The AI only suggests. Our code checks the tool is allowed and the details are valid",
         "The MCP server rejects any call that is unsigned, expired or changed",
         "Changes (send, create, cancel) run only after Confirm, and only once",
         "Not connected? A one-time sign-in link, and the token is saved encrypted"])

    stage_slide(prs, "STEP 5  \u00B7  THE WAY BACK", "Results, answer and reply", "ll5_way_back.png",
        ["The emails, events or chats from Microsoft, then the final answer from the AI",
         "A reply with Confirm / Cancel buttons, or a sign-in button",
         "Every step recorded in the audit trail"],
        ["Results are scanned for hidden instructions and treated as plain data",
         "Data is masked again before the AI sees it",
         "The reply is checked for leaked tokens, then real values are restored",
         "Chats are saved in PostgreSQL. Microsoft tokens are encrypted"])

    animation_slide(prs)
    future_slide(prs)
    s = blank(prs, WHITE); picture(s, "ll0_round_trip.png", 0, 0, w=13.333, border=False)
    prs.save(HERE / "Low-Level Architecture v3.pptx")

if __name__ == "__main__":
    high_level(); low_level(); print("saved")
