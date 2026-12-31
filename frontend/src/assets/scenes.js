// Decorative only. Never select or imply a question from the live bank.
const scenes = { part1: "interview", part2: "longturn", part3: "discussion", full: "full" };

export function sceneFor({ practiceType, trainingMode }) {
  const scene = scenes[practiceType] || scenes.full;
  const file = trainingMode === "mock" ? `mock-${scene}` : scene;
  return new URL(`./scenes/${file}.webp`, import.meta.url).href;
}
