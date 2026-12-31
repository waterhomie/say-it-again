// These are conservative transcription checks, never scoring or speaking-time
// rules. The elapsed time sent with an answer stays the recorder's duration.
const LONG_RECORDING_SECONDS = 15;

export function countTranscriptWords(text) {
  return (text.match(/[A-Za-z]+(?:['’][A-Za-z]+)*/g) || []).length;
}

// Estimate how much of a long recording has sound above its background.
// Keep just the totals, not a second copy of the recording. Energy alone
// cannot distinguish speech from noise, so unknown activity is not silence.
export function recordingActivity(decoded, lastWordAt) {
  const { sampleRate, length, numberOfChannels } = decoded;
  if (!sampleRate || !length || !numberOfChannels || length / sampleRate < LONG_RECORDING_SECONDS) return null;

  const frameSize = Math.max(1, Math.round(sampleRate * 0.05));
  const levels = new Float32Array(Math.ceil(length / frameSize));
  for (let channel = 0; channel < numberOfChannels; channel++) {
    const samples = decoded.getChannelData(channel);
    for (let frame = 0; frame < levels.length; frame++) {
      const start = frame * frameSize;
      const end = Math.min(length, start + frameSize);
      let energy = 0;
      for (let i = start; i < end; i++) energy += samples[i] * samples[i];
      if (!Number.isFinite(energy)) return null;
      levels[frame] = Math.max(levels[frame], Math.sqrt(energy / (end - start)));
    }
  }

  // Ignore a steady noise floor. Use a typical louder frame, so a few
  // seconds of loud noise cannot mask a much quieter speaker.
  const sorted = levels.slice().sort();
  const floor = sorted[Math.floor(sorted.length * 0.05)];
  const loud = sorted[Math.floor(sorted.length * 0.85)];
  const threshold = Math.max(0.0003, floor * 2.5, loud * 0.08);
  const frameSeconds = frameSize / sampleRate;
  let active = 0, tail = 0;
  for (let i = 0; i < levels.length; i++) {
    if (levels[i] < threshold) continue;
    active++;
    if (Number.isFinite(lastWordAt) && i * frameSeconds > lastWordAt + 1) tail++;
  }
  return active ? { activeSeconds: active * frameSeconds, tailSeconds: tail * frameSeconds } : null;
}

export function transcriptIsSparse(words, duration, activity, source) {
  if (duration < LONG_RECORDING_SECONDS) return false;
  if (!words) return true;
  // Live captions need about 48 words per minute of active sound. Give
  // the full recording more leeway (27). Without a usable decode, allow
  // long pauses by lowering those estimates to 18 and 9 per elapsed minute.
  const browser = source === "browser";
  const minimum = activity
    ? activity.activeSeconds * (browser ? 0.8 : 0.45)
    : duration * (browser ? 0.3 : 0.15);
  return words < Math.floor(minimum);
}

export function shouldTrustBrowserTranscript(text, duration, activity, lastWordAt) {
  const words = countTranscriptWords(text);
  const seconds = activity?.activeSeconds ?? duration;
  if (!words || (seconds >= 2.5 && words < 3) || (seconds >= 5 && words < 5)) return false;
  // A recognizer can stay open and return an all-final prefix on stop.
  // Only count sound after the last new words, not the trailing pause.
  if (activity?.tailSeconds >= 6) return false;
  // When decoding failed we cannot tell continued speech from a long pause.
  // Recheck the original file if the recognizer stopped progressing early.
  if (!activity && duration >= LONG_RECORDING_SECONDS && duration - lastWordAt >= 12) return false;
  return !transcriptIsSparse(words, duration, activity, "browser");
}

export function shouldCheckServerTranscript(words, { duration, activity, browserWords }) {
  if (transcriptIsSparse(words, duration, activity, "server")) return true;
  // A result can pass the slow-speaker threshold and still have lost most
  // of the final words already heard by the browser. Don't concatenate them.
  return duration >= LONG_RECORDING_SECONDS && browserWords >= 20 && words * 2 < browserWords;
}
