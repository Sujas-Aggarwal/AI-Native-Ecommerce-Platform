import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { uploadFile } from './api';

const RECORDING_FORMATS = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'];
const SAMPLE_INTERVAL = 30;
const END_OF_TURN = 650;
const BARGE_IN_TIME = 120;
const MAX_TURN = 35000;
const IDLE_RECORDING_LIMIT = 10000;
const MIN_VOICED_TIME = 120;

export function useVoiceConversation({ onTurn, onError }) {
  const [status, setStatus] = useState('');
  const session = useRef(null);
  const handlers = useRef({ onTurn, onError });
  useLayoutEffect(() => { handlers.current = { onTurn, onError }; }, [onTurn, onError]);

  function stopPlayback(current) {
    const playing = current.playback;
    current.playback = null;
    if (!playing) return;
    playing.controller.abort();
    clearTimeout(playing.timeout);
    playing.sources.forEach((source) => source.stop());
    if (playing.utterance) window.speechSynthesis.cancel();
  }

  function dispose() {
    const current = session.current;
    session.current = null;
    if (!current) return;
    current.controller?.abort();
    clearInterval(current.meter);
    stopPlayback(current);
    if (current.recorder?.state === 'recording') current.recorder.stop();
    current.stream?.getTracks().forEach((track) => track.stop());
    current.audio?.close().catch(() => {});
  }

  useEffect(() => dispose, []);

  function stop() {
    dispose();
    setStatus('');
  }

  function fail(current, message) {
    if (session.current !== current) return;
    stop();
    handlers.current.onError(message);
  }

  function browserVoice(current, playing, text, finish) {
    const synthesis = window.speechSynthesis;
    const voices = synthesis.getVoices().filter(({ lang }) => /^en\b/i.test(lang));
    const voice = voices.find(({ name }) => /natural|enhanced|premium|neural/i.test(name))
      ?? voices.find(({ lang }) => lang.toLowerCase() === 'en-in') ?? voices[0];
    const utterance = new SpeechSynthesisUtterance(text);
    if (voice) utterance.voice = voice;
    utterance.lang = voice?.lang || document.documentElement.lang || 'en';
    utterance.rate = 1.14;
    playing.utterance = utterance;
    utterance.onend = finish;
    utterance.onerror = finish;
    playing.timeout = setTimeout(finish, 18000);
    setStatus('Speaking…');
    synthesis.speak(utterance);
  }

  async function speak(current, text) {
    if (!text) {
      listen(current);
      return;
    }
    const playing = { controller: new AbortController(), sources: new Set() };
    current.playback = playing;
    const stillPlaying = () => session.current === current && current.playback === playing;
    const finish = () => {
      if (!stillPlaying()) return;
      stopPlayback(current);
      setStatus('Listening…');
    };
    listen(current);
    if (current.fallbackUntil > Date.now()) {
      browserVoice(current, playing, text, finish);
      return;
    }
    setStatus('Getting reply audio…');
    playing.timeout = setTimeout(() => playing.controller.abort(), 3500);
    let queued = false;
    let ended = false;
    let next = 0;
    let leftover = new Uint8Array();
    try {
      const response = await fetch('/api/assistant/speak', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
        signal: playing.controller.signal,
      });
      if (!response.ok || !response.body) throw new Error('Speech stream unavailable');
      const reader = response.body.getReader();
      try {
        while (stillPlaying()) {
          const { done, value } = await reader.read();
          if (done || !stillPlaying()) break;
          const bytes = new Uint8Array(leftover.length + value.length);
          bytes.set(leftover);
          bytes.set(value, leftover.length);
          const size = bytes.length - bytes.length % 2;
          leftover = bytes.slice(size);
          if (!size) continue;
          const buffer = current.audio.createBuffer(1, size / 2, 24000);
          const samples = buffer.getChannelData(0);
          const pcm = new DataView(bytes.buffer);
          for (let index = 0; index < samples.length; index += 1) {
            samples[index] = pcm.getInt16(index * 2, true) / 32768;
          }
          const source = current.audio.createBufferSource();
          source.buffer = buffer;
          source.connect(current.audio.destination);
          source.onended = () => {
            playing.sources.delete(source);
            if (ended && !playing.sources.size) finish();
          };
          const startAt = Math.max(current.audio.currentTime + (queued ? 0.008 : 0.06), next);
          source.start(startAt);
          playing.sources.add(source);
          next = startAt + buffer.duration;
          if (!queued) {
            queued = true;
            clearTimeout(playing.timeout);
            setStatus('Speaking…');
          }
        }
      } finally {
        await reader.cancel().catch(() => {});
      }
    } catch {
      // Keep any audio that was already received. Use the browser voice if the stream never started.
    }
    if (!stillPlaying()) return;
    clearTimeout(playing.timeout);
    ended = true;
    if (!queued) {
      current.fallbackUntil = Date.now() + 30000;
      browserVoice(current, playing, text, finish);
    }
    else if (!playing.sources.size) finish();
  }

  async function respond(current, blob) {
    const controller = new AbortController();
    current.controller = controller;
    try {
      setStatus('Transcribing…');
      const { text } = await uploadFile('/api/assistant/transcribe', blob, { signal: controller.signal });
      if (session.current !== current) return;
      const command = text.toLowerCase().replace(/[^a-z ]/g, '').trim();
      if (/^(?:please )?(?:stop listening|stop voice(?: mode| conversation)?|end voice (?:chat|mode|conversation)|end the conversation)(?: please)?$/.test(command)) {
        stop();
        return;
      }
      setStatus('Working on your request…');
      const reply = await handlers.current.onTurn(text, controller);
      if (session.current === current) {
        const announcement = current.announcement;
        current.announcement = null;
        if (announcement?.after) await announcement.after.catch(() => {});
        if (session.current === current) speak(current, announcement?.text || reply);
      }
    } catch (error) {
      if (session.current !== current) return;
      if (error.status === 422) listen(current);
      else fail(current, error.message);
    } finally {
      if (current.controller === controller) current.controller = null;
    }
  }

  function listen(current) {
    if (session.current !== current) return;
    const tracks = current.stream.getAudioTracks();
    let recorder;
    try {
      recorder = new MediaRecorder(current.stream, current.mimeType ? { mimeType: current.mimeType } : {});
    } catch {
      fail(current, 'The microphone couldn’t restart. You can restart the voice conversation.');
      return;
    }
    tracks.forEach((track) => { track.enabled = true; });
    current.recorder = recorder;
    const chunks = [];
    const samples = new Float32Array(current.analyser.fftSize);
    let voiced = 0;
    let lastVoice = 0;
    let noise = 0.003;
    let started = performance.now();
    let previousSample = started;
    let ending = false;
    recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
    recorder.onerror = () => fail(current, 'The microphone stopped recording. Restart voice conversation or type your request.');
    recorder.onstop = () => {
      if (session.current !== current) return;
      clearInterval(current.meter);
      current.recorder = null;
      if (current.playback || voiced < MIN_VOICED_TIME || !chunks.length) {
        listen(current);
        return;
      }
      tracks.forEach((track) => { track.enabled = false; });
      respond(current, new Blob(chunks, { type: recorder.mimeType || chunks[0].type }));
    };
    function startRecording() {
      try {
        recorder.start();
        started = performance.now();
      } catch {
        fail(current, 'The microphone couldn’t restart. You can restart the voice conversation.');
      }
    }
    if (!current.playback) {
      startRecording();
      if (session.current !== current) return;
      setStatus('Listening…');
    }
    current.meter = setInterval(() => {
      if (ending) return;
      current.analyser.getFloatTimeDomainData(samples);
      const level = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
      const now = performance.now();
      const aboveThreshold = level >= Math.max(current.playback ? 0.025 : 0.012, noise * 3);
      if (recorder.state === 'inactive' && (!current.playback || aboveThreshold)) startRecording();
      if (session.current !== current) return;
      if (aboveThreshold) {
        voiced += Math.min(now - previousSample, SAMPLE_INTERVAL);
        lastVoice = now;
      } else if (!lastVoice) {
        noise = noise * 0.95 + level * 0.05;
      }
      previousSample = now;
      if (current.playback && voiced >= BARGE_IN_TIME) {
        stopPlayback(current);
        setStatus('Listening…');
      }
      if (recorder.state === 'recording' && (
        (lastVoice && now - lastVoice >= (current.playback ? BARGE_IN_TIME : END_OF_TURN))
        || now - started >= (lastVoice ? MAX_TURN : IDLE_RECORDING_LIMIT)
      )) {
        ending = true;
        recorder.stop();
      }
    }, SAMPLE_INTERVAL);
  }

  async function start() {
    if (session.current) return;
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AudioContext || !window.MediaRecorder
        || !window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      handlers.current.onError('Two-way voice isn’t available in this browser. You can type your request.');
      return;
    }
    const current = {};
    session.current = current;
    setStatus('Starting microphone…');
    try {
      current.audio = new AudioContext();
      await current.audio.resume();
      if (session.current !== current) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (session.current !== current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      current.stream = stream;
      current.analyser = current.audio.createAnalyser();
      current.audio.createMediaStreamSource(stream).connect(current.analyser);
      current.mimeType = RECORDING_FORMATS.find((format) => MediaRecorder.isTypeSupported(format));
      stream.getAudioTracks().forEach((track) => {
        track.addEventListener('ended', () => fail(current, 'The microphone disconnected. Restart voice conversation to continue.'));
      });
      listen(current);
    } catch {
      fail(current, 'The microphone couldn’t start. Check browser microphone access or type your request.');
    }
  }

  async function announce(text, after) {
    const current = session.current;
    if (!current?.stream) return;
    if (current.controller) {
      current.announcement = { text, after };
      return;
    }
    clearInterval(current.meter);
    const recorder = current.recorder;
    if (recorder) {
      recorder.onstop = null;
      if (recorder.state !== 'inactive') recorder.stop();
      current.recorder = null;
    }
    stopPlayback(current);
    current.stream.getAudioTracks().forEach((track) => { track.enabled = false; });
    if (after) await after.catch(() => {});
    if (session.current === current) speak(current, text);
  }

  return { status, start, stop, announce };
}
