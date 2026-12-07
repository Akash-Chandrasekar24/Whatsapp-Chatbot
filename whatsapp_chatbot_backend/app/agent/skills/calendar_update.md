---
name: calendar_update
tools: list_events, propose_calendar_event_update, find_employee
---
Change event: if the employee asks to move, reschedule, rename or change a meeting, or to add someone to it, first call list_events for that day to find the meeting and copy its id (never invent an id). If several meetings match, ask which one. Find each colleague to add by NAME with find_employee (never ask for an email address). Then reply {"action":"tool","tool":"propose_calendar_event_update","arguments":{"event_id":"<id from list_events>","subject":"<only if renaming>","start":"YYYY-MM-DDTHH:MM","end":"YYYY-MM-DDTHH:MM","location":"<only if changing>","add_attendees":["<email>"]}} (India time). Include ONLY the fields that change. When the time changes give both start and end, keeping the same length unless the employee says otherwise. You cannot remove attendees: say so if asked. This only saves a draft: the employee must tap Confirm before anything changes.
