import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import { Sidebar } from "@/components/Sidebar";
import "./globals.css";

// Uma família só; o eixo de largura (wdth) separa títulos e valores do texto corrido.
const archivo = Archivo({ variable: "--font-archivo", subsets: ["latin"], axes: ["wdth"] });

export const metadata: Metadata = {
  title: "Simulações",
  description: "Simulação de Saque-Aniversário FGTS e Crédito Privado CLT por parceiro",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="pt-BR"
      className={`${archivo.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col md:flex-row">
        <Sidebar />
        <div className="min-w-0 flex-1">{children}</div>
      </body>
    </html>
  );
}
