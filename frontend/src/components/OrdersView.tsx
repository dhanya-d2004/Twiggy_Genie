import { useEffect, useState } from 'react';
import { CheckCircle2, Clock, Package, RefreshCw, XCircle } from 'lucide-react';
import { api } from '../api';
import type { OrderDetail, OrderListItem } from '../types';

const FLOW = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'];

export function OrdersView() {
  const [orders, setOrders] = useState<OrderListItem[]>([]);
  const [selected, setSelected] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [cancelling, setCancelling] = useState(false);

  const loadOrders = async () => {
    setLoading(true);
    try {
      const list = await api.listOrders();
      setOrders(list);
      if (list.length > 0 && !selected) {
        const detail = await api.getOrder(list[0].order_id);
        setSelected(detail);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrders();
  }, []);

  useEffect(() => {
    if (!selected) return;
    if (selected.status === 'DELIVERED' || selected.status === 'CANCELLED') return;
    const es = new EventSource(`/api/orders/${encodeURIComponent(selected.order_id)}/events`, {
      withCredentials: true,
    });
    es.addEventListener('order_status', async () => {
      try {
        const detail = await api.getOrder(selected.order_id);
        setSelected(detail);
        setOrders((prev) =>
          prev.map((o) => (o.order_id === detail.order_id ? { ...o, status: detail.status } : o)),
        );
        if (detail.status === 'DELIVERED' || detail.status === 'CANCELLED') es.close();
      } catch {
        // ignore
      }
    });
    return () => es.close();
  }, [selected?.order_id, selected?.status]);

  const selectOrder = async (orderId: string) => {
    const detail = await api.getOrder(orderId);
    setSelected(detail);
  };

  const handleCancel = async (orderId: string) => {
    setCancelling(true);
    try {
      const updated = await api.cancelOrder(orderId);
      setSelected(updated);
      setOrders((prev) => prev.map((o) => (o.order_id === orderId ? { ...o, status: updated.status } : o)));
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Cannot cancel order');
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto p-6 grid grid-cols-1 md:grid-cols-12 gap-5">
      <div className="md:col-span-5 bg-white rounded-2xl border border-stone-200 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-stone-100 flex items-center justify-between bg-stone-50/70">
          <div className="flex items-center gap-2">
            <Package className="w-4 h-4 text-twiggy-600" />
            <h2 className="text-sm font-bold text-stone-900">Your Orders</h2>
          </div>
          <button onClick={loadOrders} className="p-1.5 rounded-lg hover:bg-stone-200/60 text-stone-500">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
        <div className="divide-y divide-stone-100 max-h-[70vh] overflow-y-auto scrollbar-thin">
          {orders.length === 0 ? (
            <div className="p-8 text-center text-xs text-stone-400">No orders yet. Start ordering with Genie!</div>
          ) : (
            orders.map((o) => (
              <button
                key={o.order_id}
                type="button"
                onClick={() => selectOrder(o.order_id)}
                className={`w-full text-left p-4 hover:bg-stone-50 transition ${
                  selected?.order_id === o.order_id ? 'bg-twiggy-50/60 border-l-4 border-twiggy-500' : ''
                }`}
              >
                <div className="flex items-center justify-between mb-1">
                  <span className="font-mono text-xs font-bold text-stone-800">{o.order_id}</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                      o.status === 'DELIVERED'
                        ? 'bg-emerald-100 text-emerald-800'
                        : o.status === 'CANCELLED'
                        ? 'bg-red-100 text-red-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}
                  >
                    {o.status}
                  </span>
                </div>
                <div className="text-xs text-stone-600">{o.restaurant_name || 'Restaurant'}</div>
                <div className="flex items-center justify-between text-[11px] text-stone-500 mt-1">
                  <span>{o.item_count} item(s)</span>
                  <span className="font-mono font-semibold text-stone-800">₹{o.total_rupees.toFixed(2)}</span>
                </div>
              </button>
            ))
          )}
        </div>
      </div>

      <div className="md:col-span-7 bg-white rounded-2xl border border-stone-200 shadow-sm p-6">
        {!selected ? (
          <div className="h-full flex items-center justify-center text-xs text-stone-400 py-16">
            Select an order to view live tracking
          </div>
        ) : (
          <div className="space-y-5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-lg font-bold text-stone-900 font-mono">{selected.order_id}</h3>
                <p className="text-xs text-stone-500">{selected.restaurant_name}</p>
              </div>
              <div className="text-right">
                <div className="text-lg font-bold font-mono">₹{selected.total_rupees.toFixed(2)}</div>
                <div className="text-[11px] text-stone-500">{selected.status}</div>
              </div>
            </div>

            {selected.status === 'CANCELLED' ? (
              <div className="rounded-xl bg-red-50 border border-red-200 p-4 flex items-center gap-2 text-red-700 text-sm font-medium">
                <XCircle className="w-5 h-5" /> This order was cancelled.
              </div>
            ) : (
              <div className="grid grid-cols-5 gap-1.5 py-2">
                {FLOW.map((step, i) => {
                  const curIdx = FLOW.indexOf(selected.status);
                  const reached = curIdx >= i;
                  return (
                    <div key={step} className="text-center">
                      <div
                        className={`h-2 rounded-full mb-1.5 transition ${
                          reached ? 'bg-emerald-500' : 'bg-stone-200'
                        }`}
                      />
                      <div className={`text-[9px] font-bold tracking-tight ${reached ? 'text-emerald-800' : 'text-stone-400'}`}>
                        {step.replace(/_/g, ' ')}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="border-t border-stone-100 pt-4">
              <div className="text-xs font-bold text-stone-700 mb-2">Items</div>
              <ul className="space-y-1.5 text-xs">
                {selected.items.map((it, idx) => (
                  <li key={idx} className="flex justify-between">
                    <span>
                      {it.qty}× {it.name}
                    </span>
                    <span className="font-mono">₹{((it.unit_price_paise * it.qty) / 100).toFixed(2)}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="border-t border-stone-100 pt-4">
              <div className="text-xs font-bold text-stone-700 mb-2">Live Event History</div>
              <div className="space-y-1.5">
                {selected.history.map((h, i) => (
                  <div key={i} className="flex items-center gap-2 text-xs text-stone-600">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                    <span className="font-mono font-semibold">{h.status}</span>
                    <span className="text-stone-400 ml-auto flex items-center gap-1 text-[11px]">
                      <Clock className="w-3 h-3" /> {new Date(h.at).toLocaleTimeString()}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {(selected.status === 'PLACED' || selected.status === 'ACCEPTED') && (
              <div className="pt-2">
                <button
                  type="button"
                  disabled={cancelling}
                  onClick={() => handleCancel(selected.order_id)}
                  className="px-4 py-2 rounded-xl border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-semibold transition"
                >
                  {cancelling ? 'Cancelling…' : 'Cancel Order'}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

