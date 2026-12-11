"use client";

import { useEffect, useRef } from "react";
import { unlockSound } from "@/lib/sound";

const KEY = "vc_aviso_demo_visto";

/** Aviso al entrar a la portada: esto es una demostración de un casino ficticio. Se muestra una vez por sesión del navegador. */
export function DemoNotice() {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    let seen = false;
    try {
      seen = sessionStorage.getItem(KEY) === "1";
    } catch {
      /* sin almacenamiento: se muestra igual */
    }
    if (!seen && ref.current && !ref.current.open) ref.current.showModal();
  }, []);

  const close = () => {
    unlockSound(); // este toque activa el sonido de la entrada (los navegadores lo exigen)
    try {
      sessionStorage.setItem(KEY, "1");
    } catch {
      /* nada que guardar */
    }
    ref.current?.close();
  };

  return (
    <dialog
      ref={ref}
      className="demo-notice"
      aria-labelledby="demo-t"
      aria-describedby="demo-d"
      onCancel={close}
      data-testid="demo-notice"
    >
      <div className="demo-notice-top" aria-hidden="true" />
      <p className="text-[0.68rem] font-bold uppercase tracking-[0.34em] text-cyan-300">Aviso importante</p>
      <h2 id="demo-t" className="mt-2 font-serif text-3xl font-bold text-frost-50">
        Esto es una demo
      </h2>
      <div id="demo-d" className="mt-4 space-y-3 text-sm leading-relaxed text-frost-300">
        <p>
          <strong className="text-frost-50">Jaguares Casino es un casino ficticio</strong>, creado solo como proyecto de
          demostración. No es un casino real ni una empresa de apuestas.
        </p>
        <p>
          Todo se juega con <strong className="text-frost-50">créditos virtuales</strong>. Las fichas se compran con Mercado
          Pago y no se cambian por dinero: no hay retiros ni premios en efectivo. Cada compra se puede devolver completa.
        </p>
      </div>
      <button type="button" className="demo-notice-btn btn-glow mt-7" onClick={close} autoFocus data-testid="demo-ok">
        Entendido, entrar a la demo
      </button>
    </dialog>
  );
}
