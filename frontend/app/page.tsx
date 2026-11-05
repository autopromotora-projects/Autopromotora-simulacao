import Link from "next/link";
import { AllPartners } from "@/components/AllPartners";
import { OperatorGate } from "@/components/OperatorGate";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-2xl px-4 py-8 sm:px-10 sm:py-12">
      <h1 className="font-wide mb-2 text-2xl font-bold tracking-tight sm:text-3xl">Simulações</h1>
      <p className="mb-8 text-muted">
        Consulta em todos os parceiros de uma vez: veja qual banco aprovou e a melhor oferta.{" "}
        <Link href="/simular" className="font-medium text-ink underline">Simular em um banco só</Link>
      </p>
      <OperatorGate><AllPartners /></OperatorGate>
    </main>
  );
}
