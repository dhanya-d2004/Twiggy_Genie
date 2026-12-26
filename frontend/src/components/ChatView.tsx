import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Mic,
  Minus,
  Plus,
  RotateCcw,
  Send,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
  Wrench,
} from 'lucide-react';
import { api, streamChat } from '../api';
import type { CartResult, ChatMessage, PreviewData, Profile, ToolTrace } from '../types';

interface ChatViewProps {
  profile: Profile;
  onOrderPlaced?: (orderId: string) => void;
  cartRefreshKey?: number;
}

const ORDER_STATUS_TEXT: Record<string, string> = {
  PLACED: 'Order placed! Waiting for the restaurant to accept.',
  ACCEPTED: 'Restaurant accepted your order.',
  PREPARING: 'Your food is being prepared fresh in the kitchen.',
  OUT_FOR_DELIVERY: 'Out for delivery! Your rider is on the way.',
  DELIVERED: 'Delivered! Enjoy your meal.',
  CANCELLED: 'This order was cancelled.',
};

const SUGGESTIONS = [
  'Order something spicy under ₹300 that arrives in 30 minutes',
  'Show me Jain-friendly options nearby',
  'What is my usual order?',
  'Check my cart',
];

function ToolRow({ tool }: { tool: ToolTrace }) {
  const [open, setOpen] = useState(false);
  const isError = tool.status === 'error' || Boolean(tool.error_code);

  return (
    <div
      className={`rounded-lg border text-xs overflow-hidden ${
        isError
          ? 'border-red-200 bg-red-50/70'
          : tool.status === 'running'
          ? 'border-amber-200 bg-amber-50/60'
          : 'border-stone-200 bg-stone-50/80'
      }`}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-black/5 transition"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5 text-stone-500" /> : <ChevronRight className="w-3.5 h-3.5 text-stone-500" />}
        <Wrench className={`w-3.5 h-3.5 shrink-0 ${isError ? 'text-red-600' : 'text-twiggy-600'}`} />
        <span className="font-mono font-semibold text-stone-800">{tool.name}</span>
        {tool.error_code && (
          <span className="px-1.5 py-0.5 rounded bg-red-100 text-red-700 font-mono text-[10px] font-semibold">
            {tool.error_code}
          </span>
        )}
        <span className="text-stone-500 truncate flex-1">{tool.summary || (tool.status === 'running' ? 'running…' : '')}</span>
        {tool.duration_ms !== undefined && (
          <span className="text-[10px] text-stone-400 font-mono shrink-0">{tool.duration_ms}ms</span>
        )}
      </button>
      {open && (
        <div className="border-t border-stone-200/80 px-3 py-2 bg-white space-y-2">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wide text-stone-400 mb-0.5">Arguments</div>
            <pre className="text-[11px] font-mono text-stone-700 whitespace-pre-wrap break-all bg-stone-50 rounded p-1.5">
              {JSON.stringify(tool.args, null, 2)}
            </pre>
          </div>
          {tool.result && (
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-stone-400 mb-0.5">Result</div>
              <pre className="text-[11px] font-mono text-stone-700 whitespace-pre-wrap break-all bg-stone-50 rounded p-1.5 max-h-48 overflow-auto scrollbar-thin">
                {JSON.stringify(tool.result, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function PreviewCard({
  preview,
  onConfirm,
  disabled,
}: {
  preview: PreviewData;
  onConfirm: () => void;
  disabled: boolean;
}) {
  return (
    <div
      className={`rounded-xl border p-4 mt-2 ${
        preview.high_value || preview.reconfirm_step
          ? 'bg-amber-50 border-amber-300'
          : 'bg-emerald-50/60 border-emerald-200'
      }`}
    >
      <div className="flex items-start justify-between gap-2 mb-2">
        <div>
          <div className="text-xs font-bold uppercase tracking-wide text-stone-600">
            {preview.reconfirm_step ? 'Second Confirmation Required (> ₹2,000)' : 'Order Preview'}
          </div>
          {preview.restaurant_name && (
            <div className="text-sm font-semibold text-stone-900">{preview.restaurant_name}</div>
          )}
        </div>
        <div className="text-right">
          <div className="text-lg font-bold text-stone-900">₹{preview.total_rupees.toFixed(2)}</div>
          {preview.eta_min && (
            <div className="text-[11px] text-stone-600 flex items-center justify-end gap-1">
              <Clock className="w-3 h-3" /> {preview.eta_min} min
            </div>
          )}
        </div>
      </div>

      {preview.items && preview.items.length > 0 && (
        <ul className="text-xs text-stone-700 space-y-1 my-2 border-t border-b border-black/10 py-2">
          {preview.items.map((it) => (
            <li key={it.dish_id} className="flex justify-between">
              <span>
                {it.qty}× {it.name}
              </span>
              <span className="font-mono">₹{it.line_total_rupees.toFixed(2)}</span>
            </li>
          ))}
        </ul>
      )}

      {preview.address && <div className="text-[11px] text-stone-600 mb-2">Deliver to: {preview.address}</div>}

      {(preview.high_value || preview.reconfirm_step) && (
        <div className="flex items-start gap-1.5 text-xs text-amber-800 bg-amber-100/70 rounded-lg px-2.5 py-1.5 mb-3">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            {preview.reconfirm_step
              ? 'This order exceeds ₹2,000. Click below (or reply "yes") to confirm a second time and place it.'
              : 'Orders above ₹2,000 require a second explicit confirmation before being placed.'}
          </span>
        </div>
      )}

      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] font-mono text-stone-500">ID: {preview.confirmation_id}</span>
        <button
          type="button"
          disabled={disabled}
          onClick={onConfirm}
          className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold shadow-sm transition"
        >
          {preview.reconfirm_step ? 'Confirm Again & Place Order' : 'Confirm & Place Order'}
        </button>
      </div>
    </div>
  );
}

export function ChatView({ profile, onOrderPlaced, cartRefreshKey = 0 }: ChatViewProps) {
  const storageKey = `twiggy_thread_${profile.user_id}`;
  const [threadId, setThreadId] = useState(() => {
    const saved = localStorage.getItem(storageKey);
    if (saved) return saved;
    const fresh = `web_${profile.user_id}_${Date.now()}`;
    localStorage.setItem(storageKey, fresh);
    return fresh;
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [cart, setCart] = useState<CartResult | null>(null);
  const [activeOrderStatus, setActiveOrderStatus] = useState<{
    order_id: string;
    status: string;
    eta_at?: string;
  } | null>(null);
  const [listening, setListening] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voiceOutEnabled, setVoiceOutEnabled] = useState(() => localStorage.getItem('twiggy_voice_out') === 'true');
  const voiceOutRef = useRef(voiceOutEnabled);
  const recognitionRef = useRef<{ stop: () => void; abort: () => void } | null>(null);
  const utterRef = useRef<SpeechSynthesisUtterance | null>(null);
  const speakTimerRef = useRef<number | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const sseRef = useRef<EventSource | null>(null);
  const seenStatusesRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    voiceOutRef.current = voiceOutEnabled;
    localStorage.setItem('twiggy_voice_out', String(voiceOutEnabled));
    if (!voiceOutEnabled && typeof window !== 'undefined' && 'speechSynthesis' in window) {
      if (speakTimerRef.current) window.clearTimeout(speakTimerRef.current);
      window.speechSynthesis.cancel();
    }
  }, [voiceOutEnabled]);

  // Preload browser TTS voices (Chrome loads them asynchronously)
  useEffect(() => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    window.speechSynthesis.getVoices();
    const onVoices = () => window.speechSynthesis.getVoices();
    window.speechSynthesis.addEventListener?.('voiceschanged', onVoices);
    return () => {
      window.speechSynthesis.removeEventListener?.('voiceschanged', onVoices);
    };
  }, []);

  const pickVoice = (): SpeechSynthesisVoice | null => {
    const voices = window.speechSynthesis.getVoices();
    if (!voices || voices.length === 0) return null;
    return (
      voices.find((v) => v.lang.toLowerCase() === 'en-in') ||
      voices.find((v) => v.lang.toLowerCase().startsWith('en-')) ||
      voices.find((v) => v.default) ||
      voices[0]
    );
  };

  const speakText = (raw: string, force = false) => {
    if (!force && !voiceOutRef.current) return;
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      if (force) setVoiceError('Voice output is not supported in this browser.');
      return;
    }
    const clean = raw
      .replace(/[*_`#>~]+/g, ' ')
      .replace(/₹/g, 'rupees ')
      .replace(/\s+/g, ' ')
      .trim();
    if (!clean) return;

    const synth = window.speechSynthesis;
    const doSpeak = () => {
      try {
        synth.resume();
        const utter = new SpeechSynthesisUtterance(clean.slice(0, 600));
        const chosen = pickVoice();
        if (chosen) {
          utter.voice = chosen;
          utter.lang = chosen.lang;
        } else {
          utter.lang = 'en-US';
        }
        utter.rate = 1.0;
        utter.pitch = 1.0;
        utter.onerror = (e) => {
          if (e.error !== 'canceled' && e.error !== 'interrupted') {
            setVoiceError(`Voice output error: ${e.error}`);
          }
        };
        utter.onend = () => {
          if (utterRef.current === utter) utterRef.current = null;
        };
        // Keep strong ref so Chromium does not garbage-collect utterance mid-speech
        utterRef.current = utter;
        synth.speak(utter);
      } catch (err) {
        setVoiceError(err instanceof Error ? err.message : 'Voice output failed.');
      }
    };

    if (speakTimerRef.current) window.clearTimeout(speakTimerRef.current);
    // Avoid Chromium race where cancel() + immediate speak() silently drops the utterance
    if (synth.speaking || synth.pending) {
      synth.cancel();
      speakTimerRef.current = window.setTimeout(doSpeak, 80);
    } else {
      doSpeak();
    }
  };

  const toggleVoiceOut = () => {
    setVoiceError(null);
    setVoiceOutEnabled((prev) => {
      const next = !prev;
      voiceOutRef.current = next;
      if (next) {
        // Unlock Chromium speechSynthesis inside user click gesture & confirm audio works
        speakText('Voice replies enabled.', true);
      } else if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        if (speakTimerRef.current) window.clearTimeout(speakTimerRef.current);
        window.speechSynthesis.cancel();
      }
      return next;
    });
  };

  const pushOrderStatusToChat = (orderId: string, status: string, etaAt?: string) => {
    if (!orderId || !status) return;
    setActiveOrderStatus({ order_id: orderId, status, eta_at: etaAt });
    const dedupKey = `${orderId}:${status}`;
    if (seenStatusesRef.current.has(dedupKey)) return;
    seenStatusesRef.current.add(dedupKey);
    const label = ORDER_STATUS_TEXT[status] || `Order status updated to ${status}.`;
    speakText(label);
    setMessages((prev) => [
      ...prev,
      {
        id: `ord_${dedupKey}_${Date.now()}`,
        role: 'assistant',
        content: label,
        orderEvent: { order_id: orderId, status, eta_at: etaAt },
      },
    ]);
  };

  const loadCart = async () => {
    try {
      const c = await api.getCart();
      setCart(c);
    } catch {
      // ignore transient errors
    }
  };

  useEffect(() => {
    if (cartRefreshKey > 0) loadCart();
  }, [cartRefreshKey]);

  useEffect(() => {
    loadCart();
    // Restore persisted chat messages from Postgres on mount / page refresh
    const savedThread = localStorage.getItem(storageKey) || undefined;
    api
      .getChatHistory(savedThread)
      .then((hist) => {
        if (hist.thread_id) {
          setThreadId(hist.thread_id);
          localStorage.setItem(storageKey, hist.thread_id);
        }
        if (hist.messages && hist.messages.length > 0) {
          setMessages(hist.messages);
        }
      })
      .catch(() => {
        // ignore if history unavailable
      });

    // Auto-subscribe to the most recent active order so live updates keep appearing in chat
    api
      .listOrders()
      .then((list) => {
        const active = list.find(
          (o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED',
        );
        if (active) {
          setActiveOrderStatus({ order_id: active.order_id, status: active.status, eta_at: active.eta_at });
          subscribeToOrder(active.order_id);
        }
      })
      .catch(() => {
        // ignore
      });

    return () => {
      sseRef.current?.close();
      recognitionRef.current?.abort();
      if (speakTimerRef.current) window.clearTimeout(speakTimerRef.current);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [storageKey]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streaming, activeOrderStatus]);

  const subscribeToOrder = (orderId: string) => {
    sseRef.current?.close();
    const es = new EventSource(`/api/orders/${encodeURIComponent(orderId)}/events`, { withCredentials: true });
    es.addEventListener('order_status', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data);
        pushOrderStatusToChat(data.order_id, data.status, data.eta_at);
        if (data.status === 'DELIVERED' || data.status === 'CANCELLED') {
          es.close();
        }
      } catch {
        // ignore
      }
    });
    sseRef.current = es;
  };

  const sendMessage = async (rawText: string) => {
    const text = rawText.trim();
    if (!text || streaming) return;
    setInput('');

    const userMsg: ChatMessage = { id: `u_${Date.now()}`, role: 'user', content: text };
    const assistantId = `a_${Date.now()}`;
    const assistantMsg: ChatMessage = { id: assistantId, role: 'assistant', content: '', tools: [] };
    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setStreaming(true);

    let fullReply = '';
    try {
      await streamChat(text, threadId, (ev) => {
        if (ev.event === 'token') {
          const chunk = String(ev.data.text || '');
          fullReply += chunk;
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + chunk } : m)),
          );
        } else if (ev.event === 'tool_start') {
          const t: ToolTrace = {
            id: `t_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
            name: String(ev.data.name || ''),
            args: (ev.data.args as Record<string, unknown>) || {},
            status: 'running',
          };
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, tools: [...(m.tools || []), t] } : m)),
          );
        } else if (ev.event === 'tool_end') {
          const name = String(ev.data.name || '');
          const ok = ev.data.ok !== false;
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantId) return m;
              const tools = [...(m.tools || [])];
              const idx = [...tools].reverse().findIndex((x) => x.name === name && x.status === 'running');
              if (idx >= 0) {
                const realIdx = tools.length - 1 - idx;
                tools[realIdx] = {
                  ...tools[realIdx],
                  status: ok ? 'done' : 'error',
                  duration_ms: Number(ev.data.duration_ms || 0),
                  summary: String(ev.data.summary || ''),
                  error_code: (ev.data.error_code as string | null) || null,
                  result: (ev.data.result as Record<string, unknown>) || undefined,
                };
              }
              return { ...m, tools };
            }),
          );
          if (name === 'add_to_cart' || name === 'view_cart' || name === 'place_order') {
            loadCart();
          }
        } else if (ev.event === 'cart') {
          setCart(ev.data as unknown as CartResult);
        } else if (ev.event === 'preview') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, preview: ev.data as unknown as PreviewData } : m,
            ),
          );
        } else if (ev.event === 'order_status') {
          const orderId = String(ev.data.order_id || '');
          const status = String(ev.data.status || '');
          if (orderId) {
            pushOrderStatusToChat(orderId, status, ev.data.eta_at as string | undefined);
            subscribeToOrder(orderId);
            onOrderPlaced?.(orderId);
          }
        } else if (ev.event === 'error') {
          const msg = String(ev.data.message || 'An error occurred');
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, error: msg } : m)),
          );
        }
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Chat stream failed';
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, error: msg } : m)));
    } finally {
      setStreaming(false);
      if (fullReply.trim()) speakText(fullReply);
    }
  };

  const handleReset = async () => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    await api.resetChat(threadId);
    setMessages([]);
    const fresh = `web_${profile.user_id}_${Date.now()}`;
    setThreadId(fresh);
    localStorage.setItem(storageKey, fresh);
    loadCart();
  };

  const handleCartQty = async (dishId: string, newQty: number) => {
    try {
      const updated = await api.updateCartItem(dishId, Math.max(0, newQty), 'set');
      setCart(updated);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Could not update cart');
    }
  };

  const handleClearCart = async () => {
    const updated = await api.clearCart();
    setCart(updated);
  };

  const handleVoiceInput = () => {
    setVoiceError(null);
    // Click again while listening to stop cleanly
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      return;
    }

    const SR = (window as unknown as { SpeechRecognition?: new () => unknown; webkitSpeechRecognition?: new () => unknown }).SpeechRecognition ||
      (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition;
    if (!SR) {
      setVoiceError('Speech recognition requires Chrome or Edge over HTTPS or localhost.');
      return;
    }

    type SRInstance = {
      lang: string;
      continuous: boolean;
      interimResults: boolean;
      maxAlternatives: number;
      onresult: (e: {
        resultIndex: number;
        results: ArrayLike<{ isFinal?: boolean } & ArrayLike<{ transcript: string }>>;
      }) => void;
      onend: () => void;
      onerror: (e: { error?: string }) => void;
      start: () => void;
      stop: () => void;
      abort: () => void;
    };

    try {
      const rec = new SR() as SRInstance;
      rec.lang = 'en-IN';
      rec.continuous = false;
      rec.interimResults = true;
      rec.maxAlternatives = 1;

      rec.onresult = (e) => {
        let finalText = '';
        let interimText = '';
        for (let i = 0; i < e.results.length; i++) {
          const t = e.results[i]?.[0]?.transcript || '';
          if (e.results[i]?.isFinal) finalText += t;
          else interimText += t;
        }
        const text = (finalText || interimText).trim();
        if (text) setInput(text);
      };

      rec.onerror = (e) => {
        setListening(false);
        recognitionRef.current = null;
        const code = e?.error || 'unknown';
        const hints: Record<string, string> = {
          'not-allowed': 'Microphone permission denied. Allow mic access in your browser address bar.',
          'service-not-allowed': 'Speech service blocked by browser or insecure origin (use HTTPS/localhost).',
          'audio-capture': 'No microphone detected. Check your input device.',
          'no-speech': 'No speech heard. Try speaking closer to the mic.',
          network: 'Network error during speech recognition (requires internet in Chrome).',
        };
        if (code !== 'aborted') {
          setVoiceError(hints[code] || `Voice input error: ${code}`);
        }
      };

      rec.onend = () => {
        setListening(false);
        recognitionRef.current = null;
      };

      recognitionRef.current = rec;
      setListening(true);
      rec.start();
    } catch (err) {
      setListening(false);
      recognitionRef.current = null;
      setVoiceError(err instanceof Error ? err.message : 'Could not start microphone.');
    }
  };

  const activeConstraints = cart?.active_constraints || {
    diet: profile.diet,
    allergens: profile.allergens,
    max_total_rupees: null,
    max_total_paise: null,
  };

  return (
    <div className="h-[calc(100vh-4rem)] max-w-7xl mx-auto grid grid-cols-1 lg:grid-cols-12 gap-4 p-4">
      {/* Main Chat Panel */}
      <div className="lg:col-span-8 flex flex-col bg-white rounded-2xl border border-stone-200 shadow-sm overflow-hidden min-h-0">
        <div className="px-4 py-3 border-b border-stone-100 flex items-center justify-between bg-stone-50/70">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-twiggy-100 text-twiggy-600 flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-stone-900">Genie Assistant</h2>
              <p className="text-[11px] text-stone-500">
                Connected via live MCP tools · {profile.city}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={toggleVoiceOut}
              title={voiceOutEnabled ? 'Mute voice replies' : 'Read replies aloud (speech out)'}
              className={`flex items-center gap-1 text-xs font-medium px-2.5 py-1.5 rounded-lg border transition ${
                voiceOutEnabled
                  ? 'border-twiggy-300 bg-twiggy-50 text-twiggy-700'
                  : 'border-transparent text-stone-500 hover:text-stone-800 hover:bg-stone-200/60'
              }`}
            >
              {voiceOutEnabled ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
              <span className="hidden sm:inline">{voiceOutEnabled ? 'Voice On' : 'Voice Off'}</span>
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="flex items-center gap-1.5 text-xs font-medium text-stone-500 hover:text-stone-800 px-2.5 py-1.5 rounded-lg hover:bg-stone-200/60 transition"
            >
              <RotateCcw className="w-3.5 h-3.5" /> New chat
            </button>
          </div>
        </div>

        {activeOrderStatus && (
          <div className="px-4 py-2 bg-emerald-50 border-b border-emerald-200 flex items-center justify-between text-xs text-emerald-900">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              <span>
                Live tracking <strong>{activeOrderStatus.order_id}</strong>:{' '}
                <span className="font-mono font-bold">{activeOrderStatus.status}</span>
              </span>
            </div>
            {activeOrderStatus.status !== 'DELIVERED' && activeOrderStatus.status !== 'CANCELLED' && (
              <span className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-emerald-700">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" /> LIVE
              </span>
            )}
          </div>
        )}

        <div className="flex-1 overflow-y-auto p-4 space-y-4 scrollbar-thin">
          {messages.length === 0 && (
            <div className="h-full flex flex-col items-center justify-center text-center px-6 py-10">
              <div className="w-12 h-12 rounded-2xl bg-twiggy-50 text-twiggy-600 flex items-center justify-center mb-3">
                <Sparkles className="w-6 h-6" />
              </div>
              <h3 className="text-base font-bold text-stone-900 mb-1">What are you craving today?</h3>
              <p className="text-xs text-stone-500 max-w-md mb-5">
                I respect your saved <strong>{profile.diet}</strong> diet
                {profile.allergens.length > 0 ? (
                  <> and block <strong>{profile.allergens.join(', ')}</strong></>
                ) : null}{' '}
                in code on every search, add, preview, and order. You can talk in English or Hinglish.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 w-full max-w-lg">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => sendMessage(s)}
                    className="text-left text-xs px-3.5 py-2.5 rounded-xl border border-stone-200 hover:border-twiggy-500 hover:bg-twiggy-50/50 text-stone-700 transition"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[85%] space-y-2 ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
                {m.tools && m.tools.length > 0 && (
                  <div className="space-y-1">
                    {m.tools.map((t) => (
                      <ToolRow key={t.id} tool={t} />
                    ))}
                  </div>
                )}

                {m.orderEvent ? (
                  <div
                    className={`rounded-xl border px-3.5 py-2.5 text-xs flex items-center gap-2.5 ${
                      m.orderEvent.status === 'CANCELLED'
                        ? 'bg-red-50 border-red-200 text-red-800'
                        : m.orderEvent.status === 'DELIVERED'
                        ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
                        : 'bg-sky-50 border-sky-200 text-sky-900'
                    }`}
                  >
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <div>
                      <div className="font-mono font-bold text-[10px] uppercase tracking-wider opacity-80">
                        {m.orderEvent.order_id} · {m.orderEvent.status.replace(/_/g, ' ')}
                      </div>
                      <div className="font-medium mt-0.5">{m.content}</div>
                    </div>
                  </div>
                ) : (m.content || (streaming && m.role === 'assistant' && !m.error)) ? (
                  <div
                    className={`rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap leading-relaxed ${
                      m.role === 'user'
                        ? 'bg-twiggy-600 text-white rounded-br-sm'
                        : 'bg-stone-100 text-stone-800 rounded-bl-sm'
                    }`}
                  >
                    {m.content || (
                      <span className="inline-flex gap-1 py-1">
                        <span className="w-1.5 h-1.5 rounded-full bg-stone-400 animate-bounce" />
                        <span className="w-1.5 h-1.5 rounded-full bg-stone-400 animate-bounce [animation-delay:120ms]" />
                        <span className="w-1.5 h-1.5 rounded-full bg-stone-400 animate-bounce [animation-delay:240ms]" />
                      </span>
                    )}
                    {m.role === 'assistant' && m.content && (
                      <button
                        type="button"
                        onClick={() => speakText(m.content, true)}
                        title="Read this message aloud"
                        className="ml-2 inline-flex align-middle text-stone-400 hover:text-twiggy-600 transition"
                      >
                        <Volume2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                ) : null}

                {m.preview && (
                  <PreviewCard
                    preview={m.preview}
                    disabled={streaming}
                    onConfirm={() => sendMessage('yes')}
                  />
                )}

                {m.error && (
                  <div className="rounded-xl bg-red-50 border border-red-200 text-red-700 px-3.5 py-2 text-xs">
                    {m.error}
                  </div>
                )}
              </div>
            </div>
          ))}
          <div ref={bottomRef} />
        </div>

        {voiceError && (
          <div className="px-4 py-2 border-t border-amber-200 bg-amber-50 text-amber-800 text-xs flex items-center justify-between gap-2">
            <span>{voiceError}</span>
            <button
              type="button"
              onClick={() => setVoiceError(null)}
              className="text-[11px] font-semibold underline shrink-0"
            >
              Dismiss
            </button>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage(input);
          }}
          className="p-3 border-t border-stone-100 bg-white flex items-center gap-2"
        >
          <button
            type="button"
            onClick={handleVoiceInput}
            title={listening ? 'Stop listening' : 'Voice input (Chrome/Edge)'}
            className={`p-2.5 rounded-xl border transition ${
              listening
                ? 'border-red-300 bg-red-50 text-red-600 animate-pulse'
                : 'border-stone-200 text-stone-500 hover:text-stone-800 hover:bg-stone-50'
            }`}
          >
            <Mic className="w-4 h-4" />
          </button>
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={streaming}
            placeholder="Try: 'spicy veg under ₹300, no peanuts, arrives in 30 min' or 'haan order kar do'"
            className="flex-1 rounded-xl border border-stone-200 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-twiggy-500"
          />
          <button
            type="submit"
            disabled={streaming || !input.trim()}
            className="px-4 py-2.5 rounded-xl bg-twiggy-600 hover:bg-twiggy-700 disabled:opacity-50 text-white font-medium text-sm flex items-center gap-1.5 transition"
          >
            <Send className="w-4 h-4" /> Send
          </button>
        </form>
      </div>

      {/* Live Cart & Active Constraints Panel */}
      <div className="lg:col-span-4 flex flex-col bg-white rounded-2xl border border-stone-200 shadow-sm overflow-hidden min-h-0">
        <div className="px-4 py-3 border-b border-stone-100 flex items-center justify-between bg-stone-50/70">
          <div className="flex items-center gap-2">
            <ShoppingBag className="w-4 h-4 text-twiggy-600" />
            <h2 className="text-sm font-bold text-stone-900">Live Cart</h2>
          </div>
          {cart && cart.items.length > 0 && (
            <button
              type="button"
              onClick={handleClearCart}
              className="text-[11px] font-medium text-red-600 hover:underline flex items-center gap-1"
            >
              <Trash2 className="w-3 h-3" /> Clear
            </button>
          )}
        </div>

        {/* Active Constraint Chips */}
        <div className="px-4 py-3 border-b border-stone-100 bg-emerald-50/40">
          <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-emerald-800 mb-2">
            <ShieldCheck className="w-3.5 h-3.5" /> Active Guardrails
          </div>
          <div className="flex flex-wrap gap-1.5">
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-800 capitalize">
              {activeConstraints.diet}
            </span>
            {activeConstraints.allergens.map((a) => (
              <span
                key={a}
                className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-red-100 text-red-800"
              >
                No {a.replace('_', ' ')}
              </span>
            ))}
            {activeConstraints.max_total_rupees !== null && (
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-100 text-amber-800">
                Under ₹{activeConstraints.max_total_rupees}
              </span>
            )}
          </div>
        </div>

        {/* Cart Body */}
        <div className="flex-1 overflow-y-auto p-4 scrollbar-thin">
          {!cart || cart.items.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center text-stone-400 py-8">
              <ShoppingBag className="w-10 h-10 mb-2 opacity-30" />
              <p className="text-xs font-medium">Your cart is empty</p>
              <p className="text-[11px] mt-1">Ask Genie to add dishes and they appear here live.</p>
            </div>
          ) : (
            <div className="space-y-3">
              {cart.restaurant_name && (
                <div className="flex items-center justify-between text-xs pb-2 border-b border-stone-100">
                  <span className="font-bold text-stone-800">{cart.restaurant_name}</span>
                  {cart.eta_min && (
                    <span className="text-stone-500 flex items-center gap-1">
                      <Clock className="w-3 h-3" /> {cart.eta_min} min
                    </span>
                  )}
                </div>
              )}

              {cart.items.map((item) => (
                <div key={item.dish_id} className="flex items-start justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-stone-800 truncate">{item.name}</div>
                    <div className="text-[11px] text-stone-500">
                      ₹{item.unit_price_rupees.toFixed(2)} · Spice {item.spice}/5
                      {item.restaurant_name && cart.restaurant_name?.startsWith('Multiple restaurants') && (
                        <span className="ml-1 text-twiggy-700 font-medium">· {item.restaurant_name}</span>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => handleCartQty(item.dish_id, item.qty - 1)}
                      className="w-6 h-6 rounded-md border border-stone-200 flex items-center justify-center hover:bg-stone-100"
                    >
                      <Minus className="w-3 h-3" />
                    </button>
                    <span className="w-5 text-center font-mono font-semibold">{item.qty}</span>
                    <button
                      type="button"
                      onClick={() => handleCartQty(item.dish_id, item.qty + 1)}
                      className="w-6 h-6 rounded-md border border-stone-200 flex items-center justify-center hover:bg-stone-100"
                    >
                      <Plus className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              ))}

              {cart.warnings && cart.warnings.length > 0 && (
                <div className="space-y-1.5 pt-2">
                  {cart.warnings.map((w, i) => (
                    <div
                      key={i}
                      className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5 flex items-start gap-1.5"
                    >
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Cart Footer */}
        {cart && cart.items.length > 0 && (
          <div className="p-4 border-t border-stone-100 bg-stone-50/70 space-y-2.5">
            <div className="flex items-center justify-between text-sm font-bold text-stone-900">
              <span>Total</span>
              <span className="font-mono">₹{cart.total_rupees.toFixed(2)}</span>
            </div>
            <button
              type="button"
              disabled={streaming || !cart.restaurant_is_open}
              onClick={() => sendMessage('preview my order')}
              className="w-full py-2.5 rounded-xl bg-twiggy-600 hover:bg-twiggy-700 disabled:opacity-50 text-white text-xs font-semibold transition shadow-sm"
            >
              Preview Order
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

