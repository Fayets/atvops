/**
 * Cómo se ve cada closer en el podio 3D: tono de piel y de pelo, peinado, contextura y
 * ropa. Salen de mirar sus fotos. Quien todavía no tiene los suyos recibe un muñeco
 * genérico, siempre el mismo para el mismo nombre.
 *
 * peinado: 'corto' (rapado a los costados) · 'jopo' (volumen arriba, caído a un lado) ·
 *          'cortina' (más largo, raya al medio)
 */
const RASGOS = {
  nick: {
    piel: '#dba983', pelo: '#2a1c13', ojos: '#4a3220', peinado: 'corto', ancho: 1.16,
    tatuajes: true, sonrisa: 'abierta', cejas: 1, remera: 0x1b1a1d, pantalon: 0x2b303b,
  },
  juampi: {
    piel: '#cf9c74', pelo: '#15100d', ojos: '#2c1d14', peinado: 'jopo', ancho: 0.97,
    sonrisa: 'leve', cejas: 1.45, remera: 0xefe9dc, pantalon: 0x34435c,
  },
  cris: {
    piel: '#eccbae', pelo: '#5b4130', ojos: '#4b3a2a', peinado: 'cortina', ancho: 0.94,
    bigote: true, sonrisa: 'leve', cejas: 0.9, remera: 0x27313f, pantalon: 0xb7a685,
  },
};

const PIELES = ['#e3b990', '#d6a57e', '#ecc9a8', '#c99670'];
const PELOS = ['#2a1c13', '#15100d', '#4a3424', '#6b4a2b'];
const PEINADOS = ['corto', 'jopo', 'corto', 'cortina'];
const REMERAS = [0x1b1a1d, 0x27313f, 0x3b3f36, 0xefe9dc];

const clave = (nombre) => String(nombre || '').normalize('NFD').replace(/[̀-ͯ]/g, '')
  .trim().toLowerCase().split(/\s+/)[0] || '';

/** Los rasgos de una persona del equipo, por su primer nombre. */
export function rasgosDe(nombre) {
  const k = clave(nombre);
  if (RASGOS[k]) return RASGOS[k];
  let n = 0;
  for (const c of k) n = (n * 31 + c.charCodeAt(0)) >>> 0;
  return {
    piel: PIELES[n % 4], pelo: PELOS[(n >> 2) % 4], ojos: '#3a2a1e', peinado: PEINADOS[(n >> 4) % 4],
    ancho: 1, sonrisa: 'leve', cejas: 1, remera: REMERAS[(n >> 6) % 4], pantalon: 0x34435c,
  };
}
