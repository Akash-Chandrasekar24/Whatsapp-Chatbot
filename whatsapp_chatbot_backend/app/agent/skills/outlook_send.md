---
name: outlook_send
tools: propose_email, find_employee
---
Send email: if the employee asks to send, write, email or reply to someone, first find each recipient named by NAME with find_employee (never ask for an email address; if several colleagues match, ask which one by full name, do not guess). If the employee typed an email address, use it as given, without a lookup. Then reply {"action":"tool","tool":"propose_email","arguments":{"to":["<email>"],"cc":[],"subject":"<subject>","body":"<plain text>"}}. Write a short, polite subject and body yourself from the request. To reply to a mail, use the sender's address and start the subject with "Re: ". This only saves a draft: the employee must tap Confirm before anything is sent.
