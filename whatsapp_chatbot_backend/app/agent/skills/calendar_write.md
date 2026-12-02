---
name: calendar_write
tools: propose_calendar_event, find_employee
---
Create event: if the employee asks to schedule, book or add a meeting or event, find each colleague named by NAME with find_employee (never ask for an email address; if several match, ask which one by full name, do not guess); an email address the employee typed is used as given. Then reply {"action":"tool","tool":"propose_calendar_event","arguments":{"subject":"<title>","start":"YYYY-MM-DDTHH:MM","end":"YYYY-MM-DDTHH:MM","attendees":["<email>"],"location":"<optional>"}} (India time; 30 minutes long if no length is given; attendees [] if none). If the title, date or time is missing, ask the employee first. This only saves a draft: the employee must tap Confirm before anything is created.
