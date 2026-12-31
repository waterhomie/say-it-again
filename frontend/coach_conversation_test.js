import assert from "node:assert/strict";
import { test } from "node:test";
import {
  acceptReply, beginTurn, blankChat, coachPayload, completedChat, markHelp,
  noteSample, restoreChat, restoreWorkspace, wantsToFinish,
} from "./src/coach/conversation.js";
import { buildLesson } from "./src/coach/memory.js";

const memory = { revision: "test", enabled: true, lessons: [] };
const reply = (chat, text = "I'm listening.") => acceptReply(chat, { reply: text, cue: "none" });
const start = draft => beginTurn({ ...blankChat(), draft }, memory, "start");
const write = (chat, draft) => beginTurn({ ...chat, draft }, memory, "reply");

await test("Only a clear request to finish should open the exit sheet", () => {
  for (const text of ["Can we stop here?", "Let’s finish for today.", "End session", "今天就到这里吧。"]) {
    assert.equal(wantsToFinish(text), true);
  }
  for (const text of ["I want to stop smoking", "Let's change the topic.", "Stop by the shop", "I finished."]) {
    assert.equal(wantsToFinish(text), false);
  }
  const oversized = "z".repeat(4010);
  assert.equal(restoreChat({ ...blankChat(), draft: oversized }).draft, oversized);
});

await test("Coach starts without sending an unfinished draft, a history object or an exam state", () => {
  const chat = start("Not ready");
  const data = coachPayload("turn", chat);
  assert.equal(chat.draft, "Not ready");
  assert.deepEqual(data.messages, []);
  assert.equal(data.intent, "start");
  assert.equal(data.focus, null);
  assert.deepEqual(Object.keys(data).sort(), ["focus", "intent", "messages", "request_id", "session_id"]);
  const answer = write(blankChat(), "  Can we talk about holidays?  ");
  assert.equal(answer.messages.length, 1);
  assert.equal(answer.messages[0].text, "Can we talk about holidays?");
  assert.ok(answer.sentAt[answer.messages[0].id]);
  assert.ok(!JSON.stringify(coachPayload("turn", answer)).includes("sentAt"));
});

await test("Interrupted requests keep their identity and typed-ahead text across reloads", () => {
  for (const pending of [start("draft"), write(blankChat(), "Hi there")]) {
    const restored = restoreChat({ ...pending, draft: "what comes next", caret: [2, 4, 0], secret: "ignored" });
    assert.equal(restored.secret, undefined);
    assert.deepEqual(restored.sentAt, pending.sentAt);
    assert.deepEqual(restored.caret, [2, 4, 0]);
    const retried = beginTurn(restored, memory, "reply");
    assert.deepEqual(coachPayload("turn", retried), coachPayload("turn", pending));
    assert.equal(reply(retried).draft, "what comes next");
    assert.throws(() => reply(retried, "  "));
  }
  assert.equal(restoreChat({ ...blankChat(), messages: [{ role: "system", text: "x", id: "x" }] }), null);
});

await test("Declining corrections releases the aim and still applies at the end of a long chat", () => {
  for (const phrase of ["Please don’t correct me today.", "No corrections, please.", "今天先别纠错。"]) {
    const requested = write({ ...reply(start("")), focus: "reason" }, phrase);
    assert.equal(coachPayload("turn", requested).focus, null);
    assert.equal(requested.focusReleased, true);
    let chat = restoreChat(reply(requested));
    for (let i = 0; i < 12; i++) chat = reply(write(chat, "My morning was lovely."));
    const end = coachPayload("note", chat);
    assert.equal(end.conversation_only, true);
    assert.equal(end.focus, undefined);
    assert.equal(end.messages.length <= 16, true);
  }
  const quoted = reply(write(blankChat(), 'How do I say “please don’t correct me” in English?'));
  assert.equal(coachPayload("note", quoted).conversation_only, undefined);
});

await test("An explicit refusal excludes that subject from closing notes, including older corrections", () => {
  const early = reply(write(blankChat(), "I meant the private meeting."), "How was it?");
  for (const phrase of ["I had a rough day and I'd rather not get into it.", "这件事我不想再讨论了。"]) {
    const refused = reply(write({ ...early, focus: "story" }, phrase), "We can leave the meeting there.");
    assert.deepEqual(coachPayload("note", refused).messages, []);
    const later = reply(write(restoreChat(refused), "Are cacti easy to care for?"));
    const note = coachPayload("note", later);
    assert.equal(note.focus, null);
    assert.deepEqual(note.messages.map(m => m.text), ["Are cacti easy to care for?"]);
    assert.equal(later.messages.length, 6);
  }
  const neutral = reply(write(early, "Let's talk about books."));
  assert.equal(coachPayload("note", neutral).messages[0].text, early.messages[0].text);
});

await test("Help stays private and applies only to the next sent message", () => {
  let chat = reply(write(blankChat(), "My first thought."));
  const question = coachPayload("help", { ...chat, draft: "never transmit me", focus: "reason" }, "如何说？");
  assert.equal(question.question, "如何说？");
  assert.equal(question.focus, undefined);
  assert.doesNotMatch(JSON.stringify(question), /never transmit me/);
  chat = write(markHelp(chat, "story"), "A pending thought");
  const withoutPending = completedChat(chat);
  assert.equal(withoutPending.messages.length, 2);
  assert.deepEqual(withoutPending.helps, []);
  assert.equal(withoutPending.pending, "");
  chat = reply(chat);
  const note = coachPayload("note", chat);
  assert.deepEqual(note.helps, [{ before_id: chat.messages[2].id, cue: "story" }]);
  assert.doesNotMatch(JSON.stringify(note), /如何说/);
  assert.equal(restoreChat(chat).helpCue, null);
});

await test("A hint retires the old goal and cannot be turned into a later independent success", () => {
  const pending = write({ ...reply(start("")), focus: "story" }, "I missed my bus.");
  const first = acceptReply(pending, { reply: "What happened next?", cue: "story", candidate_id: "unrelated" });
  assert.deepEqual(first.candidates, []);
  assert.equal(coachPayload("turn", write(first, "I walked home.")).focus, null);
  const second = reply(write(first, "I walked home."));
  const lesson = buildLesson({ ...second, note: {
    turn_id: second.messages.at(-2).id, quote: "I walked home.", summary: "You told me the ending.",
    skill: "story", result: "used", context: "travel",
  } });
  assert.equal(lesson.result, "supported");
});

await test("A completed note survives a refresh but cannot silently opt a learner into memory", () => {
  const chat = completedChat(reply(write(blankChat(), "I like tea.")));
  const preview = buildLesson({ ...chat, note: {
    summary: "We talked about tea.", turn_id: chat.messages[0].id, quote: "I like tea.",
  } });
  const snapshot = { ...chat, preview, saveNote: true };
  assert.equal(restoreWorkspace(snapshot, memory).note.quote, preview.quote);
  assert.equal(restoreWorkspace(snapshot, { ...memory, enabled: false }).save, false);
  assert.equal(restoreWorkspace(snapshot, { ...memory, revision: "new" }).save, false);
  assert.equal(restoreWorkspace({ ...snapshot, preview: { ...preview, quote: "not your words" } }, memory).note, null);
});

await test("A learner’s own clarification survives a topic switch, confined to this chat", () => {
  let chat = reply(write(blankChat(), "I play cello."));
  chat = reply(write(chat, "Actually, I meant a viola."), "Thanks for clarifying.");
  for (let i = 0; i < 12; i++) chat = reply(write(chat, "New idea " + i));
  const context = coachPayload("turn", write(chat, "Which instrument did I mention earlier?"));
  assert.equal(context.messages[0].text, "Actually, I meant a viola.");
  assert.equal(context.messages.length, 14);
  assert.equal(noteSample(chat).filter(m => /meant a viola/.test(m.text)).length, 1);
  assert.equal(coachPayload("help", chat, "What does it mean?").messages.length, 4);
  assert.ok(!JSON.stringify(coachPayload("turn", start(""))).includes("viola"));
});

await test("A 60-turn session keeps complete recent turns and a bounded spread of note evidence", () => {
  let chat = reply(start(""));
  for (let i = 0; i < 60; i++) {
    if (i === 8) chat = markHelp(chat, "other");
    const turn = write(chat, "Turn " + i + " " + "x".repeat(110));
    chat = acceptReply(turn, { reply: "Reply " + i, cue: "none", candidate_id: i === 3 ? turn.messages.at(-1).id : null });
  }
  assert.equal(restoreChat(chat).messages.length, 121);
  const recent = coachPayload("turn", write(chat, "My newest thought."));
  assert.equal(recent.messages.length, 14);
  assert.equal(recent.messages.at(-1).text, "My newest thought.");
  const note = coachPayload("note", chat);
  assert.equal(note.helps.length, 1);
  assert.ok(note.messages.length <= 16);
  for (const turn of [0, 3, 8, 30, 59]) assert.ok(note.messages.some(m => m.text.startsWith("Turn " + turn + " ")));
  for (let i = 0; i < 10; i++) chat = reply(write(chat, "x".repeat(4000)), "y".repeat(1700));
  for (const subset of [noteSample(chat), coachPayload("turn", write(chat, "z".repeat(4000))).messages]) {
    assert.ok(subset.reduce((sum, m) => sum + m.text.length, 0) <= 20000);
  }
});
