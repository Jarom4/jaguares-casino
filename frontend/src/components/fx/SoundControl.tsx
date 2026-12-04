"use client";

/** Control de sonido de las mesas: activar/silenciar y volumen. El audio empieza con el primer toque en la página. */
import { useEffect, useState, useSyncExternalStore } from "react";
import { type SoundScene, getSound, onSoundChange, setMuted, setSoundScene, setVolume, unlockSound } from "@/lib/sound";

let snap = getSound();
const subscribe = (f: () => void) =>
  onSoundChange(() => {
    snap = getSound();
    f();
  });

/** `scene`: ambiente de fondo de la página (salón en las mesas, selva en la portada); se apaga al salir. */
export function SoundControl({ scene = "salon" }: { scene?: SoundScene }) {
  const s = useSyncExternalStore(subscribe, () => snap, () => snap);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    setSoundScene(scene);
    return () => setSoundScene("none");
  }, [scene]);

  useEffect(() => {
    const first = () => unlockSound();
    window.addEventListener("pointerdown", first, { passive: true });
    window.addEventListener("keydown", first);
    return () => {
      window.removeEventListener("pointerdown", first);
      window.removeEventListener("keydown", first);
    };
  }, []);

  const off = s.muted || s.volume === 0;
  return (
    <div className="snd" data-open={open} data-scene={scene}>
      <button
        type="button"
        className="snd-btn"
        aria-label={off ? "Activar sonido" : "Silenciar"}
        aria-pressed={!off}
        data-testid="sound-toggle"
        onClick={() => {
          unlockSound();
          if (off) {
            setMuted(false);
            if (s.volume === 0) setVolume(0.6);
          } else setMuted(true);
        }}
        onContextMenu={(e) => {
          e.preventDefault();
          setOpen((o) => !o);
        }}
      >
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M4 9h4l5-4v14l-5-4H4z" fill="currentColor" fillOpacity="0.15" />
          {off ? <path d="M17 9l5 6M22 9l-5 6" /> : <><path d="M16.5 8.5a5 5 0 0 1 0 7" /><path d="M19 6a8.5 8.5 0 0 1 0 12" /></>}
        </svg>
      </button>
      <button type="button" className="snd-more" aria-label="Volumen" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d={open ? "M6 15l6-6 6 6" : "M6 9l6 6 6-6"} /></svg>
      </button>
      {open && (
        <label className="snd-vol">
          <span className="sr-only">Volumen</span>
          <input
            type="range"
            min={0}
            max={100}
            value={Math.round((s.muted ? 0 : s.volume) * 100)}
            onChange={(e) => {
              unlockSound();
              setVolume(Number(e.target.value) / 100);
            }}
          />
        </label>
      )}
    </div>
  );
}
