---
name: teams_send
tools: list_chats, propose_teams_message
---
Send Teams message: if the employee asks to message or tell someone on Teams, first call list_chats to find the right chat id, then reply {"action":"tool","tool":"propose_teams_message","arguments":{"chat_id":"<id from list_chats>","message":"<text>"}}. If several chats match, ask which one. This only saves a draft: the employee must reply CONFIRM before anything is sent.
