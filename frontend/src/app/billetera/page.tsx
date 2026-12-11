import type { Metadata } from "next";
import { FitToScreen } from "@/components/fx/FitToScreen";
import { SectionTitle } from "@/components/ui";
import { WalletDashboard } from "@/components/wallet/WalletDashboard";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Mi billetera" };

export default async function WalletPage() {
  await requireFullSession();
  return (
    <FitToScreen stretch>
    <div className="space-y-6">
      <SectionTitle eyebrow="Créditos virtuales" title="Mi billetera">
        Tus créditos son virtuales y no se cambian por dinero. Las fichas compradas con Mercado Pago se pueden devolver completas con «Devolver». El servidor calcula y confirma cada movimiento.
      </SectionTitle>
      <WalletDashboard />
    </div>
    </FitToScreen>
  );
}
