import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CltWizard } from "@/components/CltWizard";
import { FgtsWizard } from "@/components/FgtsWizard";
import { PRODUCTS } from "@/lib/products";

const WIZARDS = { fgts: FgtsWizard, clt: CltWizard };

export async function generateMetadata({ params }: PageProps<"/[partner]/[product]">): Promise<Metadata> {
  const { product } = await params;
  return { title: PRODUCTS.find((p) => p.slug === product)?.title };
}

export default async function ProductPage({ params }: PageProps<"/[partner]/[product]">) {
  const { partner, product } = await params;
  const config = PRODUCTS.find((p) => p.slug === product);
  if (!config) notFound();
  const Wizard = WIZARDS[config.slug];
  return (
    <main className="w-full max-w-2xl px-4 py-8 sm:px-10 sm:py-12">
      <h1 className="font-wide mb-8 text-2xl font-bold tracking-tight sm:text-3xl">{config.title}</h1>
      {/* key: trocar de parceiro no menu reinicia o wizard do zero */}
      <Wizard key={partner} partner={partner} />
    </main>
  );
}
