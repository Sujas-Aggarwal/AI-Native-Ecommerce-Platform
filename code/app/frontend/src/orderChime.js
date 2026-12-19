// Unlock Web Audio during the customer's click, then play only after the order succeeds.
export function armOrderChime() {
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return null;
  try {
    const audio = new Audio();
    const unlocked = audio.resume().catch(() => {});
    const close = () => { if (audio.state !== 'closed') audio.close().catch(() => {}); };

    async function play() {
      try {
        await Promise.race([unlocked, new Promise((resolve) => setTimeout(resolve, 100))]);
        if (audio.state !== 'running') return;
        const start = audio.currentTime + .015;
        for (const [index, pitch] of [659.25, 880, 1046.5].entries()) {
          const note = audio.createOscillator();
          const volume = audio.createGain();
          const when = start + index * .083;
          note.type = 'sine';
          note.frequency.value = pitch;
          volume.gain.setValueAtTime(.001, when);
          volume.gain.exponentialRampToValueAtTime(.075, when + .022);
          volume.gain.exponentialRampToValueAtTime(.001, when + .24);
          note.connect(volume).connect(audio.destination);
          note.start(when);
          note.stop(when + .25);
        }
        await new Promise((resolve) => setTimeout(resolve, 450));
      } finally {
        close();
      }
    }

    return { play, close };
  } catch {
    return null;
  }
}
