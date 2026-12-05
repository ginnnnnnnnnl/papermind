# PaperMind: User Acceptance Tests

Each UAT is implemented in `backend/collab/test_uat.py` and drives the same API the
React frontend uses. Run: `python manage.py test collab.test_uat -v 2`.
All pass on PostgreSQL 16 + pgvector and on SQLite.

Cast: olivia = group owner, mike / rita = members, eve = not in the group.

| ID | Given | When | Then |
|---|---|---|---|
| UAT-01 Publish a paper | Mike is a member of NLP Lab | he uploads a PDF, waits until Ready, shares it into a collection | members see it (title, owner, summary) and can open the PDF; an outsider gets 404; unsharing unpublishes it without deleting it |
| UAT-02 Q&A | members are reviewing a collection | Mike asks a question, Rita and Olivia answer, Mike accepts Rita's answer | the question shows as answered; only the asker or owner can accept; replies can't be questions; the Questions view lists only Q&A; a hidden accepted answer is un-accepted |
| UAT-03 Moderation | Mike posts an abusive comment | Rita reports it and Olivia hides it from the moderation queue | members see a placeholder; the owner sees the original and the reason; the queue is empty |
| UAT-04 Edit history | Mike posted a comment | he edits it twice | everyone sees the latest text marked edited; Mike and the owner see 3 versions in order; other members get 403, outsiders 404; deleting erases the history |
| UAT-05 Rename collection | Olivia created a collection | she renames it | members see the new name and the last editor + time; a non-creator member can't rename it |
