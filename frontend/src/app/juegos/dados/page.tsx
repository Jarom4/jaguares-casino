import { redirect } from "next/navigation";

// El juego de Dados se retiró (diciembre de 2026). Los enlaces viejos llevan al inicio; su historial sigue en "Mis rondas".
export default function DicePage() {
  redirect("/");
}
