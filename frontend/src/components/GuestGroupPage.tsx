import { useEffect, useState } from 'react';
import { Plus, Search, ShieldCheck, Sparkles, Trash2, Users } from 'lucide-react';
import { api } from '../api';
import type { GroupMenuDish, GroupOrder } from '../types';

export function GuestGroupPage({ shareToken }: { shareToken: string }) {
  const [group, setGroup] = useState<GroupOrder | null>(null);
  const [dishes, setDishes] = useState<GroupMenuDish[]>([]);
  const [guestName, setGuestName] = useState(() => localStorage.getItem('twiggy_guest_name') || '');
  const [query, setQuery] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [addingId, setAddingId] = useState<string | null>(null);

  const loadGroup = async () => {
    try {
      const g = await api.getSharedGroup(shareToken);
      setGroup(g);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Group order not found');
    }
  };

  const loadMenu = async (q?: string) => {
    try {
      const res = await api.browseSharedGroupMenu(shareToken, q);
      setDishes(res.dishes);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadGroup();
    loadMenu();
    const timer = setInterval(loadGroup, 4000);
    return () => clearInterval(timer);
  }, [shareToken]);

  const handleAdd = async (dishId: string) => {
    const name = guestName.trim();
    if (!name) {
      setError('Please enter your name first so your friends know what you added!');
      return;
    }
    localStorage.setItem('twiggy_guest_name', name);
    setError(null);
    setAddingId(dishId);
    try {
      const updated = await api.addSharedGroupItem(shareToken, name, dishId, 1);
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add item');
    } finally {
      setAddingId(null);
    }
  };

  const handleRemove = async (itemId: number) => {
    try {
      const updated = await api.removeSharedGroupItem(shareToken, itemId);
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not remove item');
    }
  };

  if (!group && error) {
    return (
      <div className="min-h-screen bg-stone-50 flex items-center justify-center p-6">
        <div className="bg-white rounded-2xl border border-stone-200 p-8 max-w-md text-center shadow-sm">
          <Users className="w-10 h-10 text-stone-300 mx-auto mb-3" />
          <h1 className="text-lg font-bold text-stone-900 mb-1">Group order unavailable</h1>
          <p className="text-xs text-stone-500">{error}</p>
        </div>
      </div>
    );
  }

  if (!group) {
    return (
      <div className="min-h-screen bg-stone-50 flex items-center justify-center text-sm text-stone-500">
        Loading group order…
      </div>
    );
  }

  const isOpen = group.status === 'OPEN';

  return (
    <div className="min-h-screen bg-stone-50">
      <header className="bg-white border-b border-stone-200 px-4 sm:px-6 py-4 sticky top-0 z-10">
        <div className="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-twiggy-500 to-amber-500 text-white flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h1 className="text-base font-bold text-stone-900">{group.title}</h1>
              <p className="text-[11px] text-stone-500">
                {group.city} · Group {group.group_id} · Status: <strong>{group.status}</strong>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 font-semibold capitalize">
              <ShieldCheck className="w-3.5 h-3.5" /> {group.host_diet}
              {group.host_allergens.length > 0 ? ` · No ${group.host_allergens.join(', ')}` : ''}
            </span>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto p-4 sm:p-6 grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-8 space-y-4">
          <div className="bg-white rounded-2xl border border-stone-200 p-4 shadow-sm flex flex-wrap gap-3">
            <input
              type="text"
              value={guestName}
              onChange={(e) => setGuestName(e.target.value)}
              placeholder="Your name (e.g. Aarav)"
              className="w-full sm:w-52 rounded-xl border border-stone-300 px-3.5 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-twiggy-500"
            />
            <form
              onSubmit={(e) => {
                e.preventDefault();
                loadMenu(query);
              }}
              className="flex-1 flex gap-2"
            >
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-stone-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search dishes or restaurants…"
                  className="w-full rounded-xl border border-stone-300 pl-9 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-twiggy-500"
                />
              </div>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-stone-900 text-white text-xs font-semibold hover:bg-stone-800"
              >
                Search
              </button>
            </form>
          </div>

          {error && (
            <div className="rounded-xl bg-red-50 border border-red-200 text-red-700 px-4 py-2.5 text-xs font-medium">
              {error}
            </div>
          )}

          {!isOpen && (
            <div className="rounded-xl bg-amber-50 border border-amber-200 text-amber-800 px-4 py-3 text-xs font-medium">
              This group order is <strong>{group.status}</strong> and is no longer accepting new items.
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {dishes.map((d) => (
              <div key={d.dish_id} className="bg-white rounded-xl border border-stone-200 p-4 flex flex-col justify-between gap-2 shadow-sm">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-sm font-bold text-stone-900">{d.name}</h3>
                    <span className="font-mono text-sm font-bold text-stone-800">₹{d.price_rupees}</span>
                  </div>
                  <p className="text-[11px] text-stone-500 mt-0.5">
                    {d.restaurant_name} · ★ {d.rating} · {d.prep_min} min
                  </p>
                  <div className="flex gap-1.5 mt-2 text-[10px] font-semibold">
                    <span className={`px-2 py-0.5 rounded-full ${d.veg ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'}`}>
                      {d.jain ? 'Jain' : d.veg ? 'Veg' : 'Non-veg'}
                    </span>
                    <span className="px-2 py-0.5 rounded-full bg-orange-50 text-orange-700">
                      Spice {d.spice}/5
                    </span>
                  </div>
                </div>
                {isOpen && (
                  <button
                    type="button"
                    disabled={addingId === d.dish_id}
                    onClick={() => handleAdd(d.dish_id)}
                    className="mt-1 w-full py-2 rounded-lg bg-twiggy-600 hover:bg-twiggy-700 disabled:opacity-50 text-white text-xs font-semibold flex items-center justify-center gap-1"
                  >
                    <Plus className="w-3.5 h-3.5" /> {addingId === d.dish_id ? 'Adding…' : 'Add to group'}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-4">
          <div className="bg-white rounded-2xl border border-stone-200 shadow-sm p-5 sticky top-24 space-y-4">
            <div className="flex items-center justify-between border-b border-stone-100 pb-3">
              <div className="flex items-center gap-2 font-bold text-sm text-stone-900">
                <Users className="w-4 h-4 text-twiggy-600" /> Group Basket
              </div>
              <span className="font-mono text-sm font-bold text-stone-900">₹{group.total_rupees.toFixed(2)}</span>
            </div>

            {group.by_guest.length === 0 ? (
              <p className="text-xs text-stone-400 text-center py-6">No items yet — be the first to add!</p>
            ) : (
              <div className="space-y-3">
                {group.by_guest.map((gb) => (
                  <div key={gb.guest_name} className="rounded-xl bg-stone-50 border border-stone-200/80 p-3 text-xs space-y-1.5">
                    <div className="flex justify-between font-bold text-stone-800">
                      <span>{gb.guest_name}</span>
                      <span className="font-mono">₹{gb.subtotal_rupees.toFixed(2)}</span>
                    </div>
                    {gb.items.map((it) => (
                      <div key={it.id} className="flex items-center justify-between gap-2 text-stone-600">
                        <span className="truncate">
                          {it.qty}× {it.dish_name}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="font-mono">₹{it.line_total_rupees.toFixed(2)}</span>
                          {isOpen && (
                            <button
                              type="button"
                              onClick={() => handleRemove(it.id)}
                              className="text-red-500 hover:text-red-700"
                              title="Remove"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
