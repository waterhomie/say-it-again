export const AUDIO_MIME_TYPES = [
  "audio/webm",
  "audio/webm;codecs=opus",
  "audio/mp4",
  "audio/ogg",
  "audio/wav",
];

export function analyzeUserAgent(userAgent = "", platform = "", maxTouchPoints = 0) {
  const ua = String(userAgent || "");
  const devicePlatform = String(platform || "");
  const isWeChat = /MicroMessenger/i.test(ua);
  const isIPadDesktopMode = devicePlatform === "MacIntel" && Number(maxTouchPoints || 0) > 1;
  const isIOS = /iPad|iPhone|iPod/i.test(ua) || isIPadDesktopMode;
  const isAndroid = /Android/i.test(ua);
  const isMobile = isIOS || isAndroid || /Mobile/i.test(ua);
  return {
    deviceType: isMobile ? "mobile" : "desktop",
    isAndroid,
    isIOS,
    isWeChat,
  };
}

export function getPageEnvironment(overrides = {}) {
  const nav = overrides.navigator || (typeof navigator !== "undefined" ? navigator : {});
  const loc = overrides.location || (typeof window !== "undefined" ? window.location : { protocol: "", hostname: "" });
  const secureContext =
    typeof overrides.secureContext === "boolean"
      ? overrides.secureContext
      : Boolean(typeof window !== "undefined" && window.isSecureContext);
  const userAgent = nav.userAgent || "";
  const platform = nav.platform || "";
  const maxTouchPoints = nav.maxTouchPoints || 0;
  return {
    protocol: loc.protocol || "",
    https: loc.protocol === "https:" || loc.hostname === "localhost" || loc.hostname === "127.0.0.1",
    secureContext,
    userAgent,
    platform,
    maxTouchPoints,
    ...analyzeUserAgent(userAgent, platform, maxTouchPoints),
  };
}

export function getRecordingSupport(overrides = {}) {
  const nav = overrides.navigator || (typeof navigator !== "undefined" ? navigator : {});
  const win = overrides.window || (typeof window !== "undefined" ? window : {});
  const mediaDevices = Boolean(nav.mediaDevices);
  const getUserMedia = Boolean(nav.mediaDevices?.getUserMedia);
  const mediaRecorder = Boolean(win.MediaRecorder);
  const mimeSupport = Object.fromEntries(
    AUDIO_MIME_TYPES.map((type) => [
      type,
      mediaRecorder && typeof win.MediaRecorder.isTypeSupported === "function"
        ? Boolean(win.MediaRecorder.isTypeSupported(type))
        : false,
    ]),
  );
  return {
    mediaDevices,
    getUserMedia,
    mediaRecorder,
    mimeSupport,
  };
}

export function getDownloadSupport(overrides = {}) {
  const blobCtor = overrides.Blob || (typeof Blob !== "undefined" ? Blob : null);
  const urlApi = overrides.URL || (typeof URL !== "undefined" ? URL : null);
  return {
    blob: Boolean(blobCtor),
    objectUrl: Boolean(urlApi?.createObjectURL),
  };
}

export function checkLocalStorage(storage) {
  const key = "ev-runtime-diagnostics-test";
  try {
    if (storage === undefined) storage = globalThis.localStorage;
    if (!storage) return { available: false, message: "localStorage is not available." };
    storage.setItem(key, "1");
    storage.removeItem(key);
    return { available: true, message: "localStorage can write and clean up a test key." };
  } catch (_) {
    try {
      storage.removeItem(key);
    } catch (__) {
      // Ignore cleanup failure for an unavailable storage implementation.
    }
    return { available: false, message: "localStorage write failed." };
  }
}

export function runtimeRows(payload) {
  if (!payload || payload.status !== "ok") return [];
  const states = new Map([
    ["ready", "Ready"], ["missing", "Not installed"], ["disabled", "Off"],
    ["loading", "Loading…"], ["unavailable", "Unavailable"],
  ]);
  const configured = flag => flag === true ? "Configured" : flag === false ? "Not configured" : "Unknown";
  const version = /^v5-local-([0-9a-f]{16})$/.exec(payload.app_version)?.[1];
  const commit = /^[0-9a-f]{7,12}$/.test(payload.git_sha_short) ? payload.git_sha_short : null;
  return [
    ["Build", [commit, version?.slice(0, 8)].filter(Boolean).join(" · ") || "Unknown"],
    ["Feedback", configured(payload.llm_configured)],
    ["Clara’s voice", configured(payload.tts_configured)],
    ["Local speech recognition", states.get(payload.local_stt_status) || "Unknown"],
    ["Local meaning check", states.get(payload.meaning_model_status) || "Unknown"],
  ];
}

export function buildDiagnosticCopyText(snapshot) {
  const environment = snapshot.environment || {};
  const recording = snapshot.recording || {};
  const api = snapshot.api || {};
  const playback = snapshot.playback || {};
  const storage = snapshot.storage || {};
  const lines = [
    "Say It Again runtime diagnostics",
    `Time: ${snapshot.time || new Date().toISOString()}`,
    `Device: ${environment.deviceType || "unknown"}`,
    `WeChat: ${environment.isWeChat ? "yes" : "no"}`,
    `iOS: ${environment.isIOS ? "yes" : "no"}`,
    `Android: ${environment.isAndroid ? "yes" : "no"}`,
    `HTTPS: ${environment.https ? "yes" : "no"}`,
    `Secure context: ${environment.secureContext ? "yes" : "no"}`,
    `API: ${api.status || "not tested"}${api.elapsedMs != null ? ` (${api.elapsedMs} ms)` : ""}`,
    ...runtimeRows(api.runtime).map(([label, value]) => `${label}: ${value}`),
    `Recording mediaDevices: ${recording.mediaDevices ? "yes" : "no"}`,
    `Recording getUserMedia: ${recording.getUserMedia ? "yes" : "no"}`,
    `Recording MediaRecorder: ${recording.mediaRecorder ? "yes" : "no"}`,
    `MIME support: ${Object.entries(recording.mimeSupport || {})
      .map(([type, supported]) => `${type}=${supported ? "yes" : "no"}`)
      .join(", ")}`,
    `Audio playback: ${playback.status || "not tested"}`,
    `localStorage: ${storage.available ? "yes" : "no"}`,
  ];
  return lines.join("\n");
}
