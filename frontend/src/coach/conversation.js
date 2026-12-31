import { buildLesson, selectTarget } from "./memory.js";

const SKILLS = ["agreement", "story", "reason"];
const CUES = ["none", "other", ...SKILLS];
const SOURCES = ["typed", "speech", "edited"];
export const MESSAGE_LIMIT = 4000;
export const HELP_LIMIT = 1000;

// Only unambiguous commands open the existing confirmation sheet. A learner
// talking about quitting a habit or changing a topic is still making a turn.
export function wantsToFinish(text) {
  const phrase = text.trim().replace(/[.?!。？！]+$/, "").trim();
  return /^(?:(?:can we|let['’]s|i(?:['’]d like| want) to|please) )?(?:stop|finish|end)(?: (?:the |this )?(?:chat|session|conversation))?(?: here| now| for today)?$/i.test(phrase)
    || /^(?:今天就到这[里儿吧]*|先聊到这[里儿吧]*|结束(?:本次|这次)?(?:聊天|对话|练习)|不聊了)$/.test(phrase);
}
// An explicit request for conversation only also applies to the end note,
// even after the request has fallen outside the sampled exchanges.
function declinesCorrections(text) {
  return /^(?:clara[, ]+)?(?:please[, ]+)?(?:(?:don['’]t|do not|stop) correct(?:ing)? (?:me|my (?:english|grammar|mistakes))|no corrections?|i don['’]t want (?:any )?corrections?)\b/i.test(text)
    || /^(?:今天|这次|先|请|咱们|我们|就|只想|随便聊聊[,， ]*)*(?:别|不要|不用|不需要)(?:再|给我|帮我|给我做)*(?:纠错|纠正|改错|改我的)/.test(text);
}

// Changing the subject is fine. An explicit refusal to discuss it is a
// stronger boundary: the closing note should only see what comes afterwards.
function declinesTopic(text) {
  return /\b(?:rather not|don['’]t (?:really )?want to|do not want to) (?:get into|go into|discuss|talk about|share)\b/i.test(text)
    || /(?:别|不要|不想|不愿)(?:再)?(?:提起|谈论|讨论|聊这个|说这个|聊那件事|提这件事)/.test(text);
}

const validId = id => typeof id === "string" && /^[A-Za-z0-9_.:~-]{1,96}$/.test(id);
const id = () => globalThis.crypto?.randomUUID?.() ?? Date.now().toString(36) + Math.random().toString(36).slice(2);

export function blankChat() {
  return {
    session_id: id(), stage: "home", messages: [], draft: "", caret: null, source: "typed",
    focus: null, focusReleased: false, revision: "", helps: [], helpCue: null,
    candidates: [], topic: "", pending: "", request_id: "", sentAt: {},
  };
}

// Restore an allowlist of fields. Timestamps stay local and are never sent
// in the visible or hidden text of a conversation.
export function restoreChat(value) {
  if (!value || !validId(value.session_id) || !Array.isArray(value.messages)
    || typeof value.draft !== "string") return null;
  const messages = [];
  const seen = new Set();
  for (const item of value.messages) {
    if (!item || !validId(item.id) || seen.has(item.id) || !["user", "assistant"].includes(item.role)
      || typeof item.text !== "string" || !item.text.trim() || item.text.length > MESSAGE_LIMIT) return null;
    seen.add(item.id);
    messages.push(item.role === "user"
      ? { id: item.id, role: "user", text: item.text, source: SOURCES.includes(item.source) ? item.source : "edited" }
      : { id: item.id, role: "assistant", text: item.text, cue: CUES.includes(item.cue) ? item.cue : "other" });
  }
  const user = new Set(messages.filter(m => m.role === "user").map(m => m.id));
  const sentAt = Object.fromEntries([...user].flatMap(key => {
    const at = value.sentAt?.[key];
    return Number.isSafeInteger(at) && at > 0 && at <= Date.now() ? [[key, at]] : [];
  }));
  const pending = messages.at(-1)?.role === "user" ? "reply" : !messages.length && value.pending === "start" ? "start" : "";
  const helps = Array.isArray(value.helps) ? value.helps.filter(h => user.has(h?.before_id))
    .map(({ before_id, cue }) => ({ before_id, cue: CUES.includes(cue) ? cue : "other" })) : [];
  return {
    ...blankChat(), session_id: value.session_id, stage: messages.length || pending ? "chat" : "home",
    messages, sentAt, pending, request_id: pending && validId(value.request_id) ? value.request_id : id(),
    draft: value.draft, source: SOURCES.includes(value.source) ? value.source : "typed",
    caret: Array.isArray(value.caret) && value.caret.length === 3 && value.caret.every(Number.isFinite) ? value.caret : null,
    focus: SKILLS.includes(value.focus) ? value.focus : null, focusReleased: !!value.focusReleased,
    revision: typeof value.revision === "string" ? value.revision : "",
    candidates: Array.isArray(value.candidates) ? value.candidates.filter(key => user.has(key)) : [],
    helpCue: CUES.includes(value.helpCue) ? value.helpCue : null, helps,
    topic: typeof value.topic === "string" ? value.topic.slice(0, 68) : "",
  };
}

export function restoreWorkspace(snapshot, memory) {
  const chat = restoreChat(snapshot) || blankChat();
  const preview = snapshot?.preview;
  const note = !chat.pending && preview?.id === chat.session_id && Number.isSafeInteger(preview.savedAt)
    && preview.savedAt <= Date.now()
    ? buildLesson({ ...chat, note: preview }, preview.savedAt) : null;
  const save = !!(note && snapshot.saveNote && memory.enabled && !memory.error && memory.revision === chat.revision);
  return { chat, note, save };
}

// Ending may discard an interrupted turn. Its help marker must not affect
// answers that were already complete when the user asked for help.
export function completedChat(chat) {
  const pendingId = chat.pending === "reply" ? chat.messages.at(-1)?.id : null;
  const sentAt = { ...chat.sentAt };
  if (pendingId) delete sentAt[pendingId];
  return {
    ...chat, sentAt, pending: "", request_id: "", helpCue: null, draft: "", caret: null,
    messages: chat.messages.filter(m => m.id !== pendingId),
    helps: chat.helps.filter(event => event.before_id !== pendingId),
  };
}

export function beginTurn(chat, memory, intent) {
  if (chat.pending) return chat; // Retry the original turn with the same identifiers.
  const next = { ...chat, stage: "chat", pending: intent, request_id: id() };
  if (chat.stage === "home") {
    next.focus = selectTarget(memory);
    next.revision = memory.revision;
  }
  if (intent === "start") return next; // Clara starts. Never send a half-written draft.
  const turn = { id: id(), role: "user", text: chat.draft.trim(), source: chat.source };
  if (declinesCorrections(turn.text) || declinesTopic(turn.text)) {
    next.focus = null;
    next.focusReleased = true;
  }
  next.sentAt = { ...chat.sentAt, [turn.id]: Date.now() };
  next.messages = [...chat.messages, turn];
  if (chat.helpCue) next.helps = [...chat.helps, { before_id: turn.id, cue: chat.helpCue }];
  return { ...next, draft: "", caret: null, source: "typed", helpCue: null };
}

export function acceptReply(chat, response) {
  const reply = response?.reply?.trim();
  if (!reply || reply.length > 4000) throw new Error("Missing Coach reply");
  const cue = CUES.includes(response.cue) ? response.cue : "other";
  const candidate = response.candidate_id;
  const hasCandidate = candidate && chat.messages.some(m => m.role === "user" && m.id === candidate);
  return {
    ...chat, pending: "", request_id: "",
    topic: response.topic?.trim()?.slice(0, 68) || chat.topic,
    candidates: hasCandidate ? [...new Set([...chat.candidates, candidate])] : chat.candidates,
    messages: [...chat.messages, { role: "assistant", id: id(), text: reply, cue }],
    focusReleased: chat.focusReleased || !!response.release_focus || cue === chat.focus || cue === "other",
  };
}

export function markHelp(chat, cue) {
  const next = CUES.includes(cue) && cue !== "none" ? cue : "other";
  const helpCue = chat.helpCue && chat.helpCue !== next ? "other" : next;
  return { ...chat, helpCue, focusReleased: chat.focusReleased || helpCue === chat.focus || helpCue === "other" };
}

// Keep the learner's last explicit correction within this conversation. A
// truncated thread must not leave only Clara's earlier interpretation.
function lastClarification(messages) {
  return messages.findLastIndex(m => m.role === "user" && m.text.length <= 480
    && /\b(?:i (?:actually |really )?meant|what i meant|i misspoke|i said .+? not|let me (?:clarify|correct)|actually,? (?:it['’]s|it was|i meant))\b|我(?:刚才|的意思是|说错了)|更正一下/i.test(m.text));
}

// Prefer a few complete exchanges to a truncated turn. The previous assistant
// question is evidence too (e.g. who introduced the ending to a story?).
export function noteSample(chat) {
  const boundary = chat.messages.findLastIndex(m => m.role === "user" && declinesTopic(m.text));
  const users = chat.messages.map((m, i) => i > boundary && m.role === "user" ? i : -1).filter(i => i >= 0);
  if (!users.length) return [];
  const priorities = new Set([...chat.candidates, ...chat.helps.map(h => h.before_id)]);
  const special = users.filter(i => priorities.has(chat.messages[i].id));
  const clarification = lastClarification(chat.messages);
  const order = [users.at(-1), clarification, special[0], special.at(-1), users[0], users[Math.floor(users.length / 2)],
    ...special, ...users.slice().reverse()];
  const indexes = new Set();
  let chars = 0;
  let count = 0;
  for (const i of order) {
    if (i == null || i <= boundary || indexes.has(i) || count >= 8) continue;
    const afterRefusal = boundary >= 0 && i === users[0];
    const pair = !afterRefusal && chat.messages[i - 1]?.role === "assistant" ? [i - 1, i] : [i];
    const length = pair.reduce((n, index) => n + chat.messages[index].text.length, 0);
    if (chars + length > 20000) continue;
    pair.forEach(index => indexes.add(index));
    count++;
    chars += length;
  }
  return chat.messages.filter((_, i) => indexes.has(i));
}

function recent(messages, allowance, limit = 14) {
  let start = messages.length;
  while (start && start > messages.length - limit && messages[start - 1].text.length <= allowance) {
    allowance -= messages[--start].text.length;
  }
  return messages.slice(start);
}

function turnContext(messages) {
  const clarification = lastClarification(messages);
  if (clarification < 0 || clarification >= messages.length - 14) return recent(messages, 20000);
  const source = messages[clarification];
  return [source, ...recent(messages, 20000 - source.text.length, 13)];
}

export function coachPayload(action, chat, question = "") {
  const base = { session_id: chat.session_id, request_id: action === "turn" ? chat.request_id : id() };
  if (action === "note") {
    const messages = noteSample(chat);
    if (chat.messages.some(m => m.role === "user" && declinesCorrections(m.text))) {
      return { ...base, messages, conversation_only: true };
    }
    const included = new Set(messages.map(m => m.id));
    return { ...base, messages, focus: chat.focus, helps: chat.helps.filter(h => included.has(h.before_id)) };
  }
  if (action === "help") return { ...base, question, messages: recent(chat.messages.slice(-4), 20000 - question.length) };
  return { ...base, messages: turnContext(chat.messages), intent: chat.pending, focus: chat.focusReleased ? null : chat.focus };
}
