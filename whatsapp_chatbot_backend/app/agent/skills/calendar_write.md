---
name: calendar_write
tools: propose_calendar_event
---
Create event: if the employee asks to schedule, book or add a meeting or event, reply {"action":"tool","tool":"propose_calendar_event","arguments":{"subject":"<title>","start":"YYYY-MM-DDTHH:MM","end":"YYYY-MM-DDTHH:MM","attendees":["<email>"],"location":"<optional>"}} (India time; 30 minutes long if no length is given; attendees [] if none). If the title, date or time is missing, or an attendee has no email address, ask the employee first. This only saves a draft: the employee must reply CONFIRM before anything is created.
