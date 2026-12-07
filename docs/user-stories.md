# User stories (M12)

Who uses the knowledge base, what they want to do, and why. Every story below can be tried in the app.

| As a | I want to | So that |
|---|---|---|
| Employee | sign in with my own account and see only what my role allows | confidential contracts stay with procurement |
| Employee | find my chats in a sidebar, reopen, rename or delete them | I can carry on tomorrow, or on another device |
| Employee | ask follow-ups, stop a slow answer, copy an answer, rate it 👍/👎 | it works like a normal chat app |
| Employee | get a friendly reply to "hi" or "what can you do?", and suggested next questions | I know what to ask |
| Employee | see the closest passages when the documents don't answer | I can judge for myself instead of hitting a dead end |
| Employee | retry an answer that failed | a network hiccup doesn't cost me the question |
| Admin | add people with a role, reset passwords, disable accounts | I control who sees what |
| Admin | empty the knowledge base (or restore the samples), then upload my own PDFs and watch them go in | I can test on my own data |
| Admin | delete a single document | a wrong or test upload doesn't stay in the answers |
| Admin | see the 👎 answers and the unanswered questions | I know which documents are missing or unclear |
| Admin | "view as" a lower role | I can show that the access rules hold |

## Main flow (employee)
1. Open the link and sign in.
2. The sidebar shows your chats. Click **+ New chat**, or pick an example question.
3. Ask a question. The route on the right fills in step by step, and the answer comes with numbered sources.
4. Ask a follow-up ("and the Lakeside one?"), or click a suggested question under the answer.
5. Click a source to open the PDF at the cited page.
6. Rate the answer 👍 or 👎 (with a short reason).
7. Leave, reload, or come back tomorrow: the chat is still in the sidebar.

## Admin flow
1. **Knowledge → Danger zone → Empty the knowledge base**, type `RESET`. The three stages show live.
2. Drop your own PDFs on **Add documents** and watch each one's seven steps.
3. Go to **Ask** and question them.
4. **Admin → Rated not helpful / Unanswered questions** shows where the documents fall short.
5. **Knowledge → Danger zone → Restore the sample documents** brings the demo data back.
