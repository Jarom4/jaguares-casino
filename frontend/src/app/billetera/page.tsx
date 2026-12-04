import type { Metadata } from "next";
import { SectionTitle } from "@/components/ui";
import { WalletDashboard } from "@/components/wallet/WalletDashboard";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Mi billetera" };

export default async function WalletPage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <SectionTitle eyebrow="Créditos virtuales" title="Mi billetera">
        Tus créditos son virtuales y no se cambian por dinero. Los depósitos con tarjeta son de prueba (Stripe en modo prueba): no se cobra dinero real. El servidor calcula y confirma cada movimiento.
      </SectionTitle>
      <WalletDashboard />
    </div>
  );
}
