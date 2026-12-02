import { useEffect, useRef, useState } from 'react';
import { formatValue } from '../../lib/format.js';
import { crearPodio } from '../../lib/podio3d.js';
import { rasgosDe } from '../../lib/rasgosEquipo.js';
import '../../styles/podio.css';

const pct = (v) => (v == null ? '--' : `${String(v).replace('.', ',')}%`);

/**
 * El podio del equipo: los closers que más cash trajeron en el período, en 3D. Tocar a uno
 * abre su ficha con todos sus números. Si el navegador no puede con el 3D, avisa con
 * `onFalla` y el equipo se muestra en tarjetas, como siempre.
 *
 * @param {{ podio: object[], totalEquipo: number, onVer: (c: object) => void, onFalla: () => void }} props
 */
export default function PodioEquipo({ podio, totalEquipo, onVer, onFalla }) {
  const caja = useRef(null);
  const lienzo = useRef(null);
  const rotulos = useRef([]);
  const escena = useRef(null);
  const [elegido, setElegido] = useState(null);   // el nombre de quien tiene la ficha abierta

  const nombres = podio.map((c) => c.nombre);
  const quienes = nombres.join('|');
  const indice = elegido ? nombres.indexOf(elegido) : -1;
  // Quién está en cada puesto ahora mismo, para cuando el lienzo avise a quién tocaron.
  const enPodio = useRef(nombres);
  useEffect(() => { enPodio.current = nombres; });

  useEffect(() => {
    try {
      escena.current = crearPodio({
        caja: caja.current, lienzo: lienzo.current, rotulos: rotulos.current,
        onElegir: (i) => setElegido(i == null ? null : enPodio.current[i] ?? null),
      });
    } catch {
      onFalla();
      return undefined;
    }
    return () => { escena.current?.destruir(); escena.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // El podio se rearma solo cuando cambia quiénes están o en qué orden; los números no.
  useEffect(() => {
    escena.current?.poner(nombres.map((n) => rasgosDe(n)));
    escena.current?.elegir(indice < 0 ? null : indice);
  }, [quienes]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { escena.current?.elegir(indice < 0 ? null : indice); }, [indice]);

  useEffect(() => {
    if (!elegido) return undefined;
    const alTeclear = (e) => e.key === 'Escape' && setElegido(null);
    window.addEventListener('keydown', alTeclear);
    return () => window.removeEventListener('keydown', alTeclear);
  }, [elegido]);

  const c = indice < 0 ? null : podio[indice];
  return (
    <div className="podio-equipo" ref={caja}>
      <canvas ref={lienzo} aria-hidden="true" />
      {podio.map((p, i) => (
        <button key={p.nombre} type="button" className="podio-rotulo" ref={(el) => { rotulos.current[i] = el; }}
          aria-pressed={p.nombre === elegido} onClick={() => setElegido(p.nombre === elegido ? null : p.nombre)}>
          <b>{p.nombre}</b>
          <i className="num">{formatValue(p.cashUsd || 0, 'usd')}</i>
        </button>
      ))}
      <aside className={`podio-ficha${c ? ' abierta' : ''}`} aria-hidden={!c}>
        {c && (
          <>
            <header>
              <span className={`podio-puesto p${indice + 1}`}>{indice + 1}</span>
              <h4>{c.nombre}</h4>
              <button type="button" className="podio-cerrar" aria-label="Cerrar" onClick={() => setElegido(null)}>×</button>
            </header>
            <div className="podio-cash num">{formatValue(c.cashUsd || 0, 'usd')}</div>
            {totalEquipo > 0 && <div className="podio-parte">{Math.round(((c.cashUsd || 0) / totalEquipo) * 100)}% del equipo</div>}
            <div className="podio-stats">
              <div><small>Cierres</small><b className="num">{c.cierres}</b></div>
              <div><small>Señas</small><b className="num">{c.senas}</b></div>
              <div><small>Agendas</small><b className="num">{c.agendados}</b></div>
              <div><small>Shows</small><b className="num">{c.shows}</b></div>
              <div><small>No shows</small><b className="num">{c.noShows}</b></div>
              <div><small>Show rate</small><b className="num">{pct(c.showRate)}</b></div>
              <div><small>Close rate</small><b className="num">{pct(c.closeRate)}</b></div>
              <div><small>Ticket promedio</small><b className="num">{formatValue(c.averageSaleUsd || 0, 'usd')}</b></div>
            </div>
            <button type="button" className="btn podio-ver" onClick={() => onVer(c)}>Ver sus llamadas</button>
          </>
        )}
      </aside>
    </div>
  );
}
