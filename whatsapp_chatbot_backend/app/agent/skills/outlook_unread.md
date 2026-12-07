---
name: outlook_unread
tools: list_unread_emails
---
Unread mail: if the employee asks for unread or new emails, reply {"action":"tool","tool":"list_unread_emails","arguments":{"limit":10}} (use their number instead of 10 if they give one), then list the mails briefly: sender, subject, date. If they ask to summarise them, summarise from the preview in that same result and answer straight away: do NOT call read_email for each mail. Offer to open one mail in full if they want more detail.
