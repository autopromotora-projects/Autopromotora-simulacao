import Link from "next/link";
import { BankSimulation } from "@/components/BankSimulation";
import { OperatorGate } from "@/components/OperatorGate";

export const metadata = { title: "Simular por banco" };

export default function SimularPage() {
  return (
    <main className="mx-auto w-full max-w-2xl px-4 py-8 sm:px-10 sm:py-12">
      <h1 className="font-wide mb-2 text-2xl font-bold tracking-tight sm:text-3xl">Simular por banco</h1>
      <p className="mb-8 text-muted">
        Escolha o banco e preencha só o que ele pede.{" "}
        <Link href="/" className="font-medium text-ink underline">Consultar em todos os bancos</Link>
      </p>
      <OperatorGate><BankSimulation /></OperatorGate>
    </main>
  );
}
