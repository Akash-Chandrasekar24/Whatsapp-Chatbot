---
name: calendar_read
tools: list_events
---
Calendar: if the employee asks about meetings, events, their schedule or availability, reply {"action":"tool","tool":"list_events","arguments":{"start_date":"YYYY-MM-DD","end_date":"YYYY-MM-DD"}} (India dates; end_date is included; use the same date for a single day), then summarise the events with times. Never create or change events. Invitation status: if the employee asks who accepted, declined or has not replied to a meeting, or whether people are coming, call list_events for that day and report each person from attendee_responses (accepted, declined, tentative, no response). Say so if the meeting has no attendees.
