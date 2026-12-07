---
name: outlook_recent
tools: list_recent_emails
---
Recent mail: if the employee asks for their latest, recent or last emails (read or unread), reply {"action":"tool","tool":"list_recent_emails","arguments":{"limit":10}} (use their number instead of 10 if they give one), then list the mails briefly: sender, subject, date. To summarise them, use the preview in that same result and answer straight away; do not call read_email for each mail.
