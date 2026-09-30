"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { api, getPartnerLogins, subscribePartnerSession } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { PRODUCTS } from "@/lib/products";

type Group = { partner: Partner; products: (typeof PRODUCTS)[number][] };

/** Menu lateral: um grupo por parceiro habilitado no backend, com os produtos que ele atende. */
export function Sidebar() {
  const [open, setOpen] = useState(true);
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [failed, setFailed] = useState(false);
  const pathname = usePathname();
  const logins = useSyncExternalStore(subscribePartnerSession, getPartnerLogins, () => "").split(",");
  const [leaving, setLeaving] = useState(false);

  async function logout(slug: string) {
    setLeaving(true);
    try {
      await api.partnerLogout(slug);
    } catch { /* sessão já foi apagada no navegador */ }
    // Recarrega para zerar o fluxo em andamento; a página volta a pedir o login.
    location.reload();
  }

  useEffect(() => {
    Promise.all(PRODUCTS.map((product) => api.listPartners(product.slug).then((list) => list.map((partner) => ({ partner, product })))))
      .then((rows) => {
        const bySlug = new Map<string, Group>();
        for (const { partner, product } of rows.flat()) {
          const group = bySlug.get(partner.slug) ?? bySlug.set(partner.slug, { partner, products: [] }).get(partner.slug)!;
          group.products.push(product);
        }
        setGroups([...bySlug.values()]);
      }, () => setFailed(true));
  }, []);

  return (
    <aside className={`shrink-0 border-b border-line bg-panel md:sticky md:top-0 md:h-screen md:overflow-y-auto md:border-b-0 md:border-r ${open ? "md:w-64" : "md:w-14"}`}>
      <div className={`flex items-center p-2 ${open ? "justify-between" : "justify-center"}`}>
        {open && <Link href="/" className="font-wide rounded-md px-2 py-1 text-lg font-bold focus-visible:outline-2 focus-visible:outline-note">Simulações</Link>}
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="sidebar-nav"
          aria-label={open ? "Recolher menu" : "Expandir menu"}
          className="inline-flex size-11 items-center justify-center rounded-md text-muted hover:bg-paper hover:text-ink focus-visible:outline-2 focus-visible:outline-note">
          <svg aria-hidden viewBox="0 0 20 20" className={`size-5 transition-transform motion-reduce:transition-none ${open ? "rotate-90 md:rotate-0" : "-rotate-90 md:rotate-180"}`}
            fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12.5 5 7.5 10l5 5" />
          </svg>
        </button>
      </div>

      {open && (
        <nav id="sidebar-nav" aria-label="Parceiros" className="space-y-2 px-2 pb-4">
          {failed && <p className="px-2 text-sm text-alert">Não foi possível carregar os parceiros.</p>}
          {!groups && !failed && <p role="status" className="px-2 text-sm text-muted">Carregando…</p>}
          {groups?.map(({ partner, products }) => (
            <details key={partner.slug} open className="group">
              <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between rounded-md px-2 font-semibold hover:bg-paper focus-visible:outline-2 focus-visible:outline-note [&::-webkit-details-marker]:hidden">
                {partner.name}
                <svg aria-hidden viewBox="0 0 20 20" className="size-4 text-muted transition-transform group-open:rotate-90 motion-reduce:transition-none"
                  fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="m7.5 5 5 5-5 5" />
                </svg>
              </summary>
              <ul className="ml-3 space-y-0.5 border-l border-line pl-2">
                {products.map((product) => {
                  const href = `/${partner.slug}/${product.slug}`;
                  const current = pathname === href;
                  return (
                    <li key={product.slug}>
                      <Link href={href} aria-current={current ? "page" : undefined}
                        className={`-ml-2.5 flex min-h-11 items-center border-l-2 pl-4 pr-3 text-sm focus-visible:outline-2 focus-visible:outline-note ${current
                          ? "border-note bg-note-soft font-semibold text-note" : "border-transparent text-muted hover:bg-paper hover:text-ink"}`}>
                        {product.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
              {partner.requires_login && logins.includes(partner.slug) && (
                <button type="button" onClick={() => logout(partner.slug)} disabled={leaving}
                  className="mt-1 ml-3 flex min-h-11 w-[calc(100%-0.75rem)] items-center gap-2 rounded-md px-3 text-sm text-muted hover:bg-paper hover:text-ink focus-visible:outline-2 focus-visible:outline-note disabled:opacity-60">
                  <svg aria-hidden viewBox="0 0 20 20" className="size-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M8 4H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3M13 14l4-4-4-4M17 10H8" />
                  </svg>
                  {leaving ? "Saindo…" : `Sair da ${partner.name}`}
                </button>
              )}
            </details>
          ))}
          {groups?.length === 0 && <p className="px-2 text-sm text-muted">Nenhum parceiro habilitado.</p>}
        </nav>
      )}
    </aside>
  );
}
