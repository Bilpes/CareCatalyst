"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api, type User } from "@/lib/api";

export default function Nav() {
  const router = useRouter();
  const [me, setMe] = useState<User | null>(null);

  useEffect(() => {
    api
      .me()
      .then(setMe)
      .catch(() => router.replace("/login"));
  }, [router]);

  async function logout() {
    try {
      await api.logout();
    } finally {
      router.replace("/login");
    }
  }

  return (
    <header className="topnav">
      <span className="brand">CareCatalyst</span>
      <nav>
        <Link href="/">Opportunities</Link>
        <Link href="/approvals">Approvals</Link>
      </nav>
      <div className="user">
        {me && (
          <>
            <span>
              {me.full_name} · {me.roles.join(", ")}
            </span>
            <button className="secondary" onClick={logout}>
              Log out
            </button>
          </>
        )}
      </div>
    </header>
  );
}
