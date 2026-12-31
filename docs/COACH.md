# Coach · local acceptance guide

Coach opens from **New session** alongside Practice and Mock. It uses a separate [workspace](../frontend/src/coach/CoachWorkspace.jsx) and [API](../backend/routes/coach.py). The original Practice review component called `CoachLayout` still belongs to the exam flow. The build flag `VITE_COACH_ENABLED=false` hides the new entry. Rebuild the frontend after changing it. This flag controls presentation only.

## Try two conversations

1. Type your own first message or choose **Let Clara start**. Change subjects midway. Try **Ask Clara** while writing a reply. Only a deliberately attached selection should travel with the help question. **Keep writing** returns to your draft. On desktop, Enter sends and Shift+Enter inserts a newline. On a phone, the return key inserts a newline.
2. In a fresh chat, try “I listen to jazz. It help me relax.” Choose **End** → **Finish and see my note**. Check the quotation and the correction. Enable **Remember my lessons** and tap **Done**. Memory starts off.
3. On another day in the same browser and site, try a new topic. One possible reply is “I go swimming. It helps me switch off.” If Clara gave no relevant hint, a comparison can appear. Select **Look back at that moment** to check both examples.
4. Repeat with a hint, or use a different expression like “Swimming clears my head.” Neither should earn a comparison for *helps*. Repeat with a story ending and a reason for a preference. Asking directly for the missing part counts as help.
5. In **History**, forget the earlier note. Comparisons based on it must disappear. Turning memory off stops use and saving while retaining notes for inspection or deletion. **End without a note** should cause zero note requests.

## Boundaries

- Each send, explicit help request or requested note uses at most one model operation. The browser has 12 seconds for a reply or hint and 20 seconds for a note. Interrupted requests can be retried or abandoned. Retry after a network interruption can incur another call.
- Try declining a subject halfway through a chat. Only subsequent voluntary messages can supply an example for the note. With no subsequent material the browser can finish without a model call. Declining corrections also rules out language advice and skill comparisons for that note.
- Requests use online services. Conversation requests have bounded context from this chat and at most one skill name from earlier chats. The [browser](../frontend/src/coach/memory.js) verifies evidence dates, help order, input source and topic before composing any comparison. The model cannot retrieve stored chats. An independent example means no relevant help was observed in this app.
- A current draft survives a reload within its tab. Explicit pause keeps a resumable chat locally for up to seven days. Delete it separately from history. At most 20 opted-in notes from the last 30 days remain available. Expired entries are removed on access. A note can include a brief excerpt, never the full conversation as a transcript, raw audio or the private help question. Shared browser profiles can expose local data.
- Voice input goes to a draft for confirmation. Reading Clara aloud needs a local English voice. Typed and edited answers do not establish pronunciation or speaking fluency.

## Checks

Run from the repository root with the project dependencies installed.

```powershell
python -m unittest backend.coach_test
node --test frontend/coach_conversation_test.js frontend/coach_memory_test.js
powershell.exe -ExecutionPolicy Bypass -File .\scripts\check_project.ps1 -SkipInstall
node scripts/coach_trials.mjs
```

The last command previews the [synthetic scenarios](../backend/fixtures/coach_trials.json) without API traffic. For a paid run, use a running local backend configured for the real provider. Replace 8018 with its actual port.

```powershell
node scripts/coach_trials.mjs --live --port 8018 --pilot --review
node scripts/coach_trials.mjs --live --port 8018 --seed 77 --repeats 2 --review
```

The full run shares three first notes across 12 cases × 2 arms × 2 repetitions, up to 155 HTTP requests. A uses only this conversation. B can use a single prior skill. Dates are simulated. The seed fixes trial order. Provider outputs, conversation IDs and opening scenes can vary. Review the de-identified synthetic responses in `tmp/coach-trials-*/review.jsonl` before consulting the arm assignments in `results.jsonl`. Separate declined or redirected opportunities from missed evidence. Check that Clara lets the learner supply motives, answers the exact question and stops prompting after the point is made. The runner checks observable failures and timing. It cannot establish real learning gains.

## New topics across days

Preview the [independent scenarios](../backend/fixtures/coach_holdout.json) offline with `node scripts/coach_trials.mjs --holdout`. The following paired trial uses a running local backend and makes paid requests.

```powershell
node scripts/coach_trials.mjs --holdout --live --port 8018 --seed 514 --repeats 1 --review
```

For each topic, first judge whether Clara created an opening for the skill without supplying the answer. Separately inspect the evidence for agreement, story endings or reasons. Distinguish independent use, asking for help, changing direction and a turn with no comparable evidence. A different valid expression can be appropriate. Keep simulated speech separate from typed evidence. The scripted learner checks attribution across simulated days. Real learners and real recordings are still needed to evaluate progress.
