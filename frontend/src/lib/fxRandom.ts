/** Azar SOLO decorativo (partículas, texturas, llamas, sonidos): pseudoaleatorio con semilla fija (mulberry32), nunca
 *  `Math.random`. Los resultados los decide el servidor; las pruebas exigen que el navegador no use `Math.random`, así
 *  cualquier azar real que alguien agregue por error en un juego se detecta. */
let state = 0x9e3779b9;

export function fxRand(): number {
  state = (state + 0x6d2b79f5) | 0;
  let t = Math.imul(state ^ (state >>> 15), 1 | state);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
