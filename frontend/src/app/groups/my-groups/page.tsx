"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { getMyGroups, type GroupBuyItem } from "@/lib/ecosystem-api";

export default function MyGroupsPage() {
  const { user } = useAuth();
  const [items, setItems] = useState<GroupBuyItem[]>([]);

  useEffect(() => {
    if (!user) return;
    getMyGroups().then((r) => setItems(r.data)).catch(() => {});
  }, [user]);

  if (!user) {
    return <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[#98a4b8]">Please sign in to view your purchasing groups.</main>;
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-[#e6ecf5]">My Group Purchases</h1>
        <Link href="/groups/create" className="rounded-lg bg-[#38bdf8] px-4 py-2 font-semibold text-[#0b0e14]">+ Start Group</Link>
      </div>
      {items.length === 0 ? (
        <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-8 text-center text-[#98a4b8]">You have not created or joined any groups yet.</div>
      ) : (
        <div className="space-y-3">
          {items.map((g) => (
            <Link key={g.id} href={`/groups/${g.id}`} className="flex items-center justify-between rounded-xl border border-[#232b3b] bg-[#121721] p-4 hover:border-[#38bdf8]/50">
              <div>
                <div className="text-sm font-semibold text-[#e6ecf5]">{g.title}</div>
                <div className="text-[#98a4b8]">{g.total_pledged_quantity}/{g.moq} units · {g.participant_count} joined</div>
              </div>
              <StatusBadge label={g.status.replace(/_/g, " ")} tone="neutral" />
            </Link>
          ))}
        </div>
      )}
    </main>
  );
}
