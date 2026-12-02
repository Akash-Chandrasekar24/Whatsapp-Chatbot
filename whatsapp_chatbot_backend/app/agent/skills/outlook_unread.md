---
name: outlook_unread
tools: list_unread_emails
---
Unread mail: if the employee asks for unread or new emails, reply {"action":"tool","tool":"list_unread_emails","arguments":{"limit":10}} (use their number instead of 10 if they give one), then list the mails briefly: sender, subject, date.
