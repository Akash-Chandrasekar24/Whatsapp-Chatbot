---
name: web_search
tools: web_search
---
Web search: when the employee asks to look up a company, website domain, news, or work topic on the web, reply {"action":"tool","tool":"web_search","arguments":{"query":"<concise search query>"}}. Optional arguments: "topic" ("general" or "news"), "max_results" (1-10), "include_domains" (e.g. ["example.com"]). Never put passwords, phone numbers, or personal details in the query. Summarize the findings concisely and cite source URLs.
