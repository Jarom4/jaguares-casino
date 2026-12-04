/**
 * Coordinación entre escenas 3D: mientras la mesa (cartas, fichas) o la ruleta se mueven, el templo de fondo se queda
 * quieto para que el juego tenga toda la máquina. Solo presentación.
 */
export const fx3d = { gameBusyUntil: 0 };

export function markGameBusy(until: number) {
  if (until > fx3d.gameBusyUntil) fx3d.gameBusyUntil = until;
}
