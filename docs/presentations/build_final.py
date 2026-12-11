"""Single 6-slide deck. Run: python build_final.py"""
from build_decks import *

def card_grid(s, cards, top=1.3, h=2.75):
    for i, (head, fill, edge, hc, tc, items) in enumerate(cards):
        x = 0.5 + (i % 2) * 6.3; y = top + (i // 2) * (h + 0.2)
        info_card(s, x, y, 6.03, h, head, items, fill, edge, hc, tc, size=14)

def main():
    prs = new_prs()
    t = title_slide(prs, "", "WhatsApp AI Chief of Staff", "")
    for sh in t.shapes:
        if sh.has_text_frame is False and abs(sh.width - Inches(0.12)) < 10: sh.top, sh.height = Inches(2.55), Inches(1.0)
        elif sh.has_text_frame and sh.text_frame.text.startswith("WhatsApp"): sh.top = Inches(2.6)
    s = blank(prs, WHITE); picture(s, "deck_big_picture.png", 0, 0.03, w=13.333, border=False)
    s = blank(prs, WHITE); picture(s, "deck_system_architecture.png", 0, 0.03, w=13.333, border=False)
    s = blank(prs, WHITE); title_bar(s, "Low Level Diagram")
    pic, w, h = picture(s, "deck_low_level.png", 0, 1.2, h=6.0, border=False); pic.left = Inches((13.333 - w) / 2)

    s = blank(prs); title_bar(s, "Benefits", "WHY IT MATTERS")
    g, g_e = RGBColor.from_string("86D9A3"), RGBColor.from_string("86D9A3")
    card_grid(s, [
        ("Works where people already are", P1, P3, P9, INK2,
         ["Employees just chat on WhatsApp, with no new app to learn",
          "Email, calendar and Teams are handled from one conversation"]),
        ("Saves time every day", OR1, RGBColor.from_string("FDBA74"), OR9, RGBColor.from_string("7C2D12"),
         ["Book meetings, check the schedule and draft emails in seconds",
          "Fewer clicks between Outlook, Calendar and Teams"]),
        ("Safe and private by design", OK1, g, OK9, RGBColor.from_string("14532D"),
         ["Personal data is hidden before the AI ever sees it",
          "Every action uses the employee\u2019s own Microsoft login and signed requests"]),
        ("Always in control", P1, P3, P9, INK2,
         ["Nothing is sent or booked until the employee taps Confirm",
          "Admin dashboard and audit log show who did what, and when"]),
    ])

    s = blank(prs); title_bar(s, "Future enhancements", "WHAT COMES NEXT")
    fut = [
        ("Voice messages", OR1, RGBColor.from_string("FDBA74"), OR9, RGBColor.from_string("7C2D12"),
         ["Employees send a voice note, and the assistant understands it",
          "Optional spoken replies for hands-free use"]),
        ("Leave approval", OK1, g, OK9, RGBColor.from_string("14532D"),
         ["Apply for leave in WhatsApp and send it to the manager",
          "The manager approves or rejects with one tap, using the same Confirm step"]),
        ("More abilities", P1, P3, P9, INK2,
         ["Power BI reports from WhatsApp",
          "More Outlook, Calendar and Teams actions",
          "Cost and usage views for admins"]),
    ]
    for i, (h_, f, e, hc, tc, items) in enumerate(fut):
        info_card(s, 0.5 + i * 4.19, 1.4, 4.0, 4.2, h_, items, f, e, hc, tc, size=14)
    out = HERE / "WhatsApp AI Chief of Staff v3.pptx"
    prs.save(out); print("saved", out.name, len(prs.slides))

if __name__ == "__main__":
    main()
