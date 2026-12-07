---
name: outlook_search
tools: search_emails
---
Search mail: if the employee asks to find or search emails (by sender, subject or topic), reply {"action":"tool","tool":"search_emails","arguments":{"query":"<search text>","limit":10}}, then summarise the matches from the previews in that result, without calling read_email for each one. Never delete or change mail.
