import type {
  CartResult,
  DietType,
  GroupMenuDish,
  GroupOrder,
  OrderDetail,
  OrderListItem,
  PreviewData,
  Profile,
  TokenInfo,
} from './types';

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data?.detail === 'string') return data.detail;
    if (data?.detail?.message) return data.detail.message;
    if (data?.message) return data.message;
  } catch {
    // ignore
  }
  return `Request failed (${res.status})`;
}

export const api = {
  async me(): Promise<Profile | null> {
    const res = await fetch('/api/auth/me', { credentials: 'include' });
    if (res.status === 401) return null;
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async signup(payload: {
    email: string;
    password: string;
    diet: DietType;
    allergens: string[];
    budget: number;
    city: string;
    address: string;
  }): Promise<Profile> {
    const res = await fetch('/api/auth/signup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async login(email: string, password: string): Promise<Profile> {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async logout(): Promise<void> {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
  },

  async updateProfile(payload: Partial<{
    diet: DietType;
    allergens: string[];
    budget: number;
    city: string;
    address: string;
  }>): Promise<Profile> {
    const res = await fetch('/api/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async getCart(): Promise<CartResult> {
    const res = await fetch('/api/cart/items', { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async updateCartItem(dish_id: string, quantity: number, mode: 'add' | 'set' = 'set'): Promise<CartResult> {
    const res = await fetch('/api/cart/items', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ dish_id, quantity, mode }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async clearCart(): Promise<CartResult> {
    const res = await fetch('/api/cart/items', { method: 'DELETE', credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async previewOrder(): Promise<PreviewData> {
    const res = await fetch('/api/orders/preview', { method: 'POST', credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async listOrders(): Promise<OrderListItem[]> {
    const res = await fetch('/api/orders', { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async getOrder(orderId: string): Promise<OrderDetail> {
    const res = await fetch(`/api/orders/${encodeURIComponent(orderId)}`, { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async cancelOrder(orderId: string): Promise<OrderDetail> {
    const res = await fetch(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
      credentials: 'include',
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async listTokens(): Promise<TokenInfo[]> {
    const res = await fetch('/api/auth/tokens', { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async createToken(label: string): Promise<{ id: number; label: string | null; token: string; expires_at: string }> {
    const res = await fetch('/api/auth/tokens', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ label, ttl_days: 30 }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async revokeToken(id: number): Promise<void> {
    const res = await fetch(`/api/auth/tokens/${id}`, {
      method: 'DELETE',
      credentials: 'include',
    });
    if (!res.ok) throw new Error(await parseError(res));
  },

  async getChatHistory(thread_id?: string): Promise<{
    thread_id: string | null;
    messages: Array<{
      id: string;
      role: 'user' | 'assistant';
      content: string;
      preview?: PreviewData | null;
    }>;
    pending_confirmation_id: string | null;
    awaiting_high_value: boolean;
    last_preview: PreviewData | null;
  }> {
    const qs = thread_id ? `?thread_id=${encodeURIComponent(thread_id)}` : '';
    const res = await fetch(`/api/chat/history${qs}`, { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async resetChat(thread_id: string): Promise<void> {
    await fetch('/api/chat/reset', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ message: 'reset', thread_id }),
    });
  },

  // ---------- Group Orders ----------

  async createGroupOrder(title: string): Promise<GroupOrder> {
    const res = await fetch('/api/group-orders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ title }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async listGroupOrders(): Promise<GroupOrder[]> {
    const res = await fetch('/api/group-orders', { credentials: 'include' });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async mergeGroupOrder(groupId: string): Promise<{ ok: boolean; message: string; cart: CartResult; skipped: Array<{ dish_id: string; error_code: string; message: string }> }> {
    const res = await fetch(`/api/group-orders/${encodeURIComponent(groupId)}/merge`, {
      method: 'POST',
      credentials: 'include',
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async cancelGroupOrder(groupId: string): Promise<GroupOrder> {
    const res = await fetch(`/api/group-orders/${encodeURIComponent(groupId)}/cancel`, {
      method: 'POST',
      credentials: 'include',
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async getSharedGroup(shareToken: string): Promise<GroupOrder> {
    const res = await fetch(`/api/group-orders/share/${encodeURIComponent(shareToken)}`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async browseSharedGroupMenu(shareToken: string, q?: string): Promise<{ ok: boolean; city: string; dishes: GroupMenuDish[] }> {
    const qs = q ? `?q=${encodeURIComponent(q)}&limit=40` : '?limit=40';
    const res = await fetch(`/api/group-orders/share/${encodeURIComponent(shareToken)}/menu${qs}`);
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async addSharedGroupItem(shareToken: string, guest_name: string, dish_id: string, qty = 1): Promise<GroupOrder> {
    const res = await fetch(`/api/group-orders/share/${encodeURIComponent(shareToken)}/items`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ guest_name, dish_id, qty }),
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },

  async removeSharedGroupItem(shareToken: string, itemId: number): Promise<GroupOrder> {
    const res = await fetch(`/api/group-orders/share/${encodeURIComponent(shareToken)}/items/${itemId}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw new Error(await parseError(res));
    return res.json();
  },
};

export interface SSEEvent {
  event: string;
  data: Record<string, unknown>;
}

/**
 * Read POST /api/chat SSE stream with fetch (EventSource cannot send POST requests).
 */
export async function streamChat(
  message: string,
  threadId: string,
  onEvent: (ev: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({ message, thread_id: threadId }),
    signal,
  });

  if (!res.ok || !res.body) {
    throw new Error(await parseError(res));
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split('\n\n');
    buffer = blocks.pop() ?? '';

    for (const block of blocks) {
      const lines = block.split('\n');
      let eventName = 'message';
      let dataStr = '';
      for (const line of lines) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          dataStr += line.slice(5).trim();
        }
      }
      if (!dataStr) continue;
      try {
        const parsed = JSON.parse(dataStr);
        onEvent({ event: eventName, data: parsed });
      } catch {
        // ignore malformed chunk
      }
    }
  }
}

