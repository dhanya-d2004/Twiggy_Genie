import { useEffect, useState } from 'react';
import { Check, Copy, Plus, RefreshCw, ShoppingBag, Trash2, Users } from 'lucide-react';
import { api } from '../api';
import type { GroupOrder } from '../types';

export function GroupOrdersView({ onMerged }: { onMerged: () => void }) {
  const [groups, setGroups] = useState<GroupOrder[]>([]);
  const [title, setTitle] = useState('Team Lunch');
  const [creating, setCreating] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [mergingId, setMergingId] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const loadGroups = async () => {
    try {
      const list = await api.listGroupOrders();
      setGroups(list);
    } catch {
      // ignore transient errors
    }
  };

  useEffect(() => {
    loadGroups();
    const timer = setInterval(loadGroups, 5000);
    return () => clearInterval(timer);
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setCreating(true);
    setStatusMsg(null);
    try {
      await api.createGroupOrder(title.trim());
      setTitle('Team Lunch');
      await loadGroups();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Failed to create group order');
    } finally {
      setCreating(false);
    }
  };

  const copyLink = (g: GroupOrder) => {
    const url = `${window.location.origin}${g.share_path || `/group/${g.share_token}`}`;
    navigator.clipboard.writeText(url);
    setCopiedId(g.group_id);
    setTimeout(() => setCopiedId(null), 1800);
  };

  const handleMerge = async (groupId: string) => {
    if (mergingId) return;
    setMergingId(groupId);
    setStatusMsg(null);
    try {
      const res = await api.mergeGroupOrder(groupId);
      setStatusMsg(res.message);
      await loadGroups();
      onMerged();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Failed to merge group order');
    } finally {
      setMergingId(null);
    }
  };

  const handleCancel = async (groupId: string) => {
    try {
      await api.cancelGroupOrder(groupId);
      await loadGroups();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Failed to cancel group order');
    }
  };

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-5">
      <div className="bg-white rounded-2xl border border-stone-200 shadow-sm p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-twiggy-50 text-twiggy-600 flex items-center justify-center">
              <Users className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-stone-900">Group Orders</h2>
              <p className="text-xs text-stone-500">
                Share a link so friends can add dishes (no login needed). Host safety guardrails apply automatically.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={loadGroups}
            className="p-2 rounded-lg hover:bg-stone-100 text-stone-500"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleCreate} className="flex gap-2">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Group order title (e.g. Friday Team Lunch)"
            className="flex-1 rounded-xl border border-stone-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-twiggy-500"
          />
          <button
            type="submit"
            disabled={creating}
            className="px-4 py-2.5 rounded-xl bg-twiggy-600 hover:bg-twiggy-700 disabled:opacity-60 text-white text-xs font-semibold flex items-center gap-1.5"
          >
            <Plus className="w-4 h-4" /> {creating ? 'Creating…' : 'Create link'}
          </button>
        </form>

        {statusMsg && (
          <div className="mt-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 px-3.5 py-2 text-xs font-medium">
            {statusMsg}
          </div>
        )}
      </div>

      <div className="space-y-4">
        {groups.length === 0 ? (
          <div className="bg-white rounded-2xl border border-stone-200 p-10 text-center text-xs text-stone-400">
            No group orders yet. Create one above to get a shareable link!
          </div>
        ) : (
          groups.map((g) => {
            const shareUrl = `${window.location.origin}${g.share_path || `/group/${g.share_token}`}`;
            const isOpen = g.status === 'OPEN';
            return (
              <div key={g.group_id} className="bg-white rounded-2xl border border-stone-200 shadow-sm p-5 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-bold text-stone-900">{g.title}</h3>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          isOpen
                            ? 'bg-emerald-100 text-emerald-800'
                            : g.status === 'MERGED'
                            ? 'bg-blue-100 text-blue-800'
                            : 'bg-stone-100 text-stone-600'
                        }`}
                      >
                        {g.status}
                      </span>
                    </div>
                    <p className="text-xs text-stone-500 mt-0.5">
                      {g.group_id} · {g.city} · {g.item_count} item(s) · ₹{g.total_rupees.toFixed(2)}
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    {isOpen && (
                      <>
                        <button
                          type="button"
                          onClick={() => copyLink(g)}
                          className="px-3 py-1.5 rounded-lg border border-stone-200 hover:bg-stone-50 text-xs font-semibold text-stone-700 flex items-center gap-1"
                        >
                          {copiedId === g.group_id ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                          {copiedId === g.group_id ? 'Copied!' : 'Copy link'}
                        </button>
                        <button
                          type="button"
                          disabled={g.items.length === 0 || mergingId === g.group_id}
                          onClick={() => handleMerge(g.group_id)}
                          className="px-3 py-1.5 rounded-lg bg-twiggy-600 hover:bg-twiggy-700 disabled:opacity-40 text-white text-xs font-semibold flex items-center gap-1"
                        >
                          <ShoppingBag className="w-3.5 h-3.5" /> {mergingId === g.group_id ? 'Merging…' : 'Merge into Cart'}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCancel(g.group_id)}
                          className="p-1.5 rounded-lg text-red-600 hover:bg-red-50"
                          title="Cancel group order"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {isOpen && (
                  <div className="rounded-lg bg-stone-50 border border-stone-200 px-3 py-2 flex items-center justify-between gap-2 text-xs">
                    <a href={shareUrl} target="_blank" rel="noreferrer" className="font-mono text-twiggy-700 hover:underline truncate">
                      {shareUrl}
                    </a>
                    <span className="text-[10px] text-stone-400 shrink-0">Live auto-refresh</span>
                  </div>
                )}

                {g.by_guest.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                    {g.by_guest.map((gb) => (
                      <div key={gb.guest_name} className="rounded-xl bg-stone-50 border border-stone-200/80 p-3 text-xs">
                        <div className="flex justify-between font-bold text-stone-800 mb-1.5">
                          <span>{gb.guest_name}</span>
                          <span className="font-mono">₹{gb.subtotal_rupees.toFixed(2)}</span>
                        </div>
                        <ul className="space-y-1 text-stone-600">
                          {gb.items.map((it) => (
                            <li key={it.id} className="flex justify-between gap-2">
                              <span className="truncate">
                                {it.qty}× {it.dish_name}{' '}
                                <span className="text-stone-400">({it.restaurant_name})</span>
                              </span>
                              <span className="font-mono shrink-0">₹{it.line_total_rupees.toFixed(2)}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
