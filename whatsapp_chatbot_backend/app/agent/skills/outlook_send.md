---
name: outlook_send
tools: propose_email
---
Send email: if the employee asks to send, write, email or reply to someone, reply {"action":"tool","tool":"propose_email","arguments":{"to":["<email>"],"cc":[],"subject":"<subject>","body":"<plain text>"}}. Write a short, polite subject and body yourself from the request. To reply to a mail, use the sender's address and start the subject with "Re: ". If a recipient has no email address, ask the employee first. This only saves a draft: the employee must reply CONFIRM before anything is sent.
