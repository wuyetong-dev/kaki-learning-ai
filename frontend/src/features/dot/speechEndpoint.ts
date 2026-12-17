export type VoiceActivity = 'waiting' | 'speaking' | 'manual';

const SAMPLE_MS = 32;
const PAUSE_MS = 820;
const NO_INPUT_MS = 10000;

/**
 * 在浏览器中估计一句话的边界。用短窗人声频带、变化幅度和持续时间
 * 排除稳态底噪和偶发敲击。最终转写仍由服务端做语音筛选。
 */
export function monitorSpeech(
  stream: MediaStream,
  onChange: (state: VoiceActivity) => void,
  stop: () => void,
) {
  let context: AudioContext | undefined;
  let timer: number | undefined;
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
    window.clearInterval(timer);
    void context?.close().catch(() => {});
  }

  try {
    context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = context.sampleRate > 32000 ? 2048 : 1024;
    analyser.smoothingTimeConstant = 0;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const spectrum = new Float32Array(analyser.frequencyBinCount);
    const binHz = context.sampleRate / analyser.fftSize;
    const low = Math.ceil(100 / binHz);
    const high = Math.min(spectrum.length, Math.ceil(3900 / binHz));
    const started = performance.now();
    let noiseDb = -65;
    let lastVoice = 0;
    let frames = 0;
    let quietest = 0;
    let loudest = -120;
    let speaking = false;
    let speechStart = 0;

    function speechFrame(db: number) {
      if (db < Math.max(-53, noiseDb + 7)) return false;
      analyser.getFloatFrequencyData(spectrum);
      let all = 0;
      let voice = 0;
      let peak = 0;
      let peakBin = low;
      for (let i = 0; i < spectrum.length; i++) {
        const energy = 10 ** (spectrum[i] / 10);
        all += energy;
        if (i >= low && i < high) {
          voice += energy;
          if (energy > peak) {
            peak = energy;
            peakBin = i;
          }
        }
      }
      if (voice <= all * 0.45 || peak <= voice * 0.045) return false;
      // 一条纯音即使经过浏览器增益调节，也会集中在主峰及其相邻频点上。
      let tone = 0;
      for (let i = Math.max(low, peakBin - 2); i <= Math.min(high - 1, peakBin + 2); i++) {
        tone += 10 ** (spectrum[i] / 10);
      }
      return tone < voice * 0.9;
    }

    function sample() {
      const now = performance.now();
      analyser.getFloatTimeDomainData(samples);
      let energy = 0;
      for (const value of samples) energy += value * value;
      const db = 10 * Math.log10(Math.max(1e-10, energy / samples.length));

      if (speechFrame(db)) {
        if (now - lastVoice > 170) {
          frames = 0;
          quietest = db;
          loudest = db;
        }
        lastVoice = now;
        frames++;
        quietest = Math.min(quietest, db);
        loudest = Math.max(loudest, db);
        if (!speaking && frames >= 5 && loudest - quietest > 3) {
          speaking = true;
          speechStart = now;
          onChange('speaking');
        }
      } else {
        // 人声间隙再估计底噪，避免说话期间把人声自身当作背景。
        const level = Math.min(-28, Math.max(-70, db));
        noiseDb += (level - noiseDb) * 0.08;
      }
      const quietFor = now - lastVoice;
      const noInput = now - started >= NO_INPUT_MS && quietFor > 200;
      // 称呼老师之后常有一次停顿，先给学生留出组织问题的时间。
      const pause = lastVoice - speechStart < 1200 ? 1050 : PAUSE_MS;
      if (speaking ? quietFor >= pause : noInput) {
        close();
        stop();
      }
    }

    onChange('waiting');
    const audio = context;
    void audio.resume().catch(() => {
      if (closed) return;
      close();
      onChange('manual');
    });
    timer = window.setInterval(() => {
      if (audio.state === 'running') sample();
      else if (performance.now() - started > 1200) {
        close();
        onChange('manual');
      }
    }, SAMPLE_MS);
  } catch {
    close();
    onChange('manual');
  }
  return close;
}
