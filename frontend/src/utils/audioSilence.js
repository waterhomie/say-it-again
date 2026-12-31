// Amplitude is not voice activity detection. Only reject near-digital silence.
// Anything uncertain, including unsupported decoding, must reach transcription.
export function isClearlySilentAudio(audioBuffer) {
  if (!audioBuffer?.numberOfChannels || !audioBuffer?.length) return false;
  let sampleCount = 0;
  let squaredSum = 0;
  let peak = 0;
  for (let channel = 0; channel < audioBuffer.numberOfChannels; channel += 1) {
    const samples = audioBuffer.getChannelData(channel);
    const stride = Math.max(1, Math.floor(samples.length / 160000));
    for (let index = 0; index < samples.length; index += stride) {
      const amplitude = Math.abs(samples[index]);
      if (!Number.isFinite(amplitude)) return false;
      peak = Math.max(peak, amplitude);
      squaredSum += amplitude * amplitude;
      sampleCount += 1;
    }
  }
  if (!sampleCount) return false;
  return peak < 0.003 && Math.sqrt(squaredSum / sampleCount) < 0.0003;
}

// Reuse the silence check's decoded samples. The weak key lets the preview
// disappear with the in-memory recording, even after long sessions.
const previews = new WeakMap();

export function recordingPreview(blob) {
  return previews.get(blob);
}

export function previewLevels(samples, bars = 96) {
  const levels = Array.from({ length: bars }, (_, i) => {
    const start = Math.floor(i * samples.length / bars);
    const end = Math.floor((i + 1) * samples.length / bars);
    let peak = 0;
    const stride = Math.max(1, Math.floor((end - start) / 1024));
    for (let j = start; j < end; j += stride) peak = Math.max(peak, Math.abs(samples[j]));
    return peak;
  });
  const max = Math.max(...levels, 0.001);
  return levels.map(level => 3 + Math.round(24 * Math.sqrt(level / max)));
}

// Reading and decoding share one optional budget. Neither is required
// for uploading the original recording.
const DECODE_TIMEOUT_MS = 2500;

export async function recordingIsClearlySilent(blob, onDecoded, expectedDuration) {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass || !blob?.arrayBuffer) return false;
  let context, timer;
  try {
    const deadline = new Promise(resolve => { timer = window.setTimeout(resolve, DECODE_TIMEOUT_MS); });
    const bytes = await Promise.race([blob.arrayBuffer(), deadline]);
    if (!bytes) return false;
    context = new AudioContextClass();
    const decoded = await Promise.race([context.decodeAudioData(bytes), deadline]);
    if (!decoded) return false;
    // A streaming file may decode only its first segment. It cannot tell
    // us whether the rest was silent or safely replace the original upload.
    if (Number.isFinite(expectedDuration)) {
      const seconds = decoded.length / decoded.sampleRate;
      const tolerance = Math.max(1, expectedDuration * 0.02); // padding and clock drift
      if (!Number.isFinite(seconds) || seconds <= 0 || Math.abs(seconds - expectedDuration) > tolerance) return false;
    }
    const silent = isClearlySilentAudio(decoded);
    if (!silent && decoded.numberOfChannels) {
      previews.set(blob, previewLevels(decoded.getChannelData(0)));
      onDecoded?.(decoded);
    }
    return silent;
  } catch (_) {
    return false;
  } finally {
    window.clearTimeout(timer);
    if (context && context.state !== "closed") {
      // Cleanup can itself stall in a WebView. Never wait for it to submit.
      try { Promise.resolve(context.close()).catch(() => {}); } catch (_) { /* Already closed. */ }
    }
  }
}
