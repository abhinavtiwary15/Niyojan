import { Building2, MapPin, Pause, Play, Truck } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import operationsArtwork from '../../assets/relief-supply-hub.svg';
import { useLocale } from '../../i18n/locale';
import type { DeliveryPhase, SceneFocus, createReliefScene } from './ReliefSceneRenderer';

const locations = [
  { id: 'hub', label: 'site.sceneHub', detail: 'start.workflow.record', icon: Building2 },
  { id: 'route', label: 'site.sceneRoute', detail: 'start.workflow.dispatch', icon: Truck },
  { id: 'site', label: 'site.sceneSite', detail: 'start.workflow.reconcile', icon: MapPin },
] as const;
const phaseLabel = { loading: 'site.sceneLoading', travel: 'site.sceneTravel', delivered: 'site.sceneDelivered' } as const;

export function ReliefScene() {
  const { t } = useLocale();
  const frame = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<ReturnType<typeof createReliefScene> | undefined>(undefined);
  const [ready, setReady] = useState(false);
  const [focus, setFocus] = useState<SceneFocus>('hub');
  const [showProgress, setShowProgress] = useState(false);
  const [phase, setPhase] = useState<DeliveryPhase>('idle');
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const host = frame.current;
    const surface = canvas.current;
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
    if (!host || !surface || connection?.saveData || !navigator.onLine || !('IntersectionObserver' in window)) return;
    let disposed = false;
    let started = false;
    let visible = false;

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? false;
      renderer.current?.setVisible(visible);
      if (!visible || started) return;
      started = true;
      const context = surface.getContext('webgl2', { alpha: true, antialias: true });
      if (!context) return;
      void import('./ReliefSceneRenderer').then(({ createReliefScene }) => {
        if (disposed) return;
        renderer.current = createReliefScene(surface, host, context, {
          onSelect(next) {
            setFocus(next);
            setShowProgress(false);
          },
          onPhase(next) {
            setPhase(next);
            if (next === 'delivered') setPlaying(false);
          },
        });
        renderer.current.setVisible(visible);
        setReady(true);
      }).catch(() => setReady(false));
    });

    const handleLoss = () => {
      disposed = true;
      renderer.current?.dispose();
      renderer.current = undefined;
      setReady(false);
      setPlaying(false);
    };
    observer.observe(host);
    surface.addEventListener('webglcontextlost', handleLoss);
    return () => {
      disposed = true;
      observer.disconnect();
      surface.removeEventListener('webglcontextlost', handleLoss);
      renderer.current?.dispose();
      renderer.current = undefined;
    };
  }, []);

  useEffect(() => {
    if (ready) renderer.current?.setFocus(focus);
  }, [focus, ready]);

  const location = locations.find((item) => item.id === focus) ?? locations[0];
  return (
    <div className="relief-scene">
      <div className="relief-hero-art" ref={frame} aria-hidden="true" data-rendered={ready ? '3d' : 'static'}>
        <img src={operationsArtwork} alt="" width={640} height={440} />
        <canvas ref={canvas} />
      </div>
      <div className="scene-actions">
        {locations.map(({ id, label, icon: Icon }) => (
          <button className="scene-location" key={id} type="button" aria-pressed={focus === id} onClick={() => { setFocus(id); setShowProgress(false); }}>
            <Icon size={17} aria-hidden="true" />{t(label)}
          </button>
        ))}
        {ready && <button type="button" className="scene-location scene-play" onClick={() => {
          setShowProgress(true);
          if (playing) renderer.current?.pause();
          else renderer.current?.play();
          setPlaying(!playing && !matchMedia('(prefers-reduced-motion: reduce)').matches);
        }}>
          {playing ? <Pause size={17} aria-hidden="true" /> : <Play size={17} aria-hidden="true" />}
          {t(playing ? 'site.scenePause' : 'site.scenePlay')}
        </button>}
      </div>
      <p className="scene-note" aria-live="polite">{t(!showProgress || phase === 'idle' || !ready ? location.detail : phaseLabel[phase])}</p>
    </div>
  );
}
