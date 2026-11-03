import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import "./globals.css";

// Uma família só; o eixo de largura (wdth) separa títulos e valores do texto corrido.
const archivo = Archivo({ variable: "--font-archivo", subsets: ["latin"], axes: ["wdth"] });

export const metadata: Metadata = {
  title: "Simulações",
  description: "Simulação de Saque-Aniversário FGTS e Crédito Privado CLT em todos os parceiros de uma vez",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="pt-BR"
      className={`${archivo.variable} h-full antialiased`}
    >
      <body className="min-h-full">{children}</body>
    </html>
  );
}
