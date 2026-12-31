// V4 product configuration. UI copy is English (B1 level, British spelling).

export const DEFAULT_SETTINGS = {
  voice_playback_enabled: true,
};

// V4 uses a new storage key so V2/V3 snapshots (chat layout) are never
// restored into the V4 screens.
export const STORAGE_KEY = "examiner-victoria-v4-state";
export const MEMO_KEY = "examiner-victoria-v4-memo";
export const SAVED_TURNS_LIMIT = 24;

export const TRAINING_MODES = [
  { value: "practice", label: "Practice", icon: "book", testId: "mode-practice", hint: "Feedback after each answer" },
  { value: "mock", label: "Mock", icon: "clock", testId: "mode-mock", hint: "No feedback until the end" },
];

// Examples illustrate each task without revealing a question from the selected bank.
export const PRACTICE_TYPES = [
  {
    value: "part1", label: "Part 1", title: "Interview", minutes: "4–5 min",
    icon: "chat", meta: "Short questions about everyday life",
    hint: "Give a reason, then add one detail from your own life.",
    description: "Answer short questions about your daily life, interests and personal experiences.",
    example: "What do you usually do in your free time?",
  },
  {
    value: "part2", label: "Part 2", title: "Long turn", meta: "1 min prep · 2 min talk", minutes: "4 min",
    icon: "card", hint: "Use the prep minute to pick a story and two details you want to share.",
    description: "Take 1 minute to prepare, then speak for up to 2 minutes and answer a follow-up question.",
    exampleLabel: "Example cue card",
    example: "Describe a place you like to visit when you want to relax.",
  },
  {
    value: "part3", label: "Part 3", title: "Discussion", meta: "Explain and support your views", minutes: "5 min",
    icon: "discuss", hint: "State your view. Can you think of a situation where the opposite might be true?",
    description: "Discuss wider issues. Explain your opinions and support them with reasons and examples.",
    example: "How has technology changed the way people communicate?",
  },
  {
    value: "full", label: "Full", title: "Full practice", mockTitle: "Full mock test", meta: "Part 1 → 2 → 3", minutes: "12–15 min",
    icon: "bars", hint: "Pick one suggestion from my feedback and try it in your next answer.",
    description: "Practise all three parts in order. Get feedback after each answer and a recap at the end.",
    mockDescription: "Complete all three parts in one sitting. Get your report after the final question.",
    exampleLabel: "Example opening question",
    example: "Do you work or are you a student?",
  },
];

export const PART2_PREP_SECONDS = 60;
export const PART2_MIN_SECONDS = 60;
export const PART2_MAX_SECONDS = 120;
export const DESKTOP_QUERY = "(min-width: 1024px)";
