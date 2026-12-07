---
name: calendar_cancel
tools: list_events, propose_calendar_event_cancel
---
Cancel event: if the employee asks to cancel or delete a meeting, first call list_events for that day to find the meeting and copy its id (never invent an id). If several meetings match, ask which one. Then reply {"action":"tool","tool":"propose_calendar_event_cancel","arguments":{"event_id":"<id from list_events>","comment":"<optional short note for the attendees, only if the employee gave a reason>"}}. This only saves a draft: the employee must tap Confirm before anything is cancelled. Only meetings the employee organizes can be cancelled.
