"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/",                 label: "Pulse"           },
  { href: "/recommendations",  label: "For You"         },
  { href: "/timeline",         label: "Timeline"        },
  { href: "/galaxy",           label: "Galaxy"          },
  { href: "/states",           label: "States"          },
  { href: "/wrapped",          label: "Wrapped"         },
  { href: "/connect",          label: "Connect"         },
];

export default function Nav() {
  const path = usePathname();
  return (
    <nav className="fixed top-0 left-0 right-0 z-50 flex items-center justify-between px-6 py-4 bg-black/40 backdrop-blur-md border-b border-white/5">
      <span className="text-sm font-semibold tracking-widest text-white/60 uppercase">Vitune</span>
      <div className="flex gap-1">
        {LINKS.map(({ href, label }) => {
          const active = path === href;
          return (
            <Link
              key={href}
              href={href}
              className={`px-4 py-1.5 rounded-full text-sm font-medium transition-all ${
                active
                  ? "bg-white/10 text-white"
                  : "text-white/40 hover:text-white/70 hover:bg-white/5"
              }`}
            >
              {label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
