import { useEffect, useState } from 'react';
import { Check, Copy, KeyRound, Plus, Trash2 } from 'lucide-react';
import { api } from '../api';
import type { TokenInfo } from '../types';

export function ConnectView() {
  const [tokens, setTokens] = useState<TokenInfo[]>([]);
  const [label, setLabel] = useState('Claude Desktop');
  const [newToken, setNewToken] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const loadTokens = async () => {
    const list = await api.listTokens();
    setTokens(list);
  };

  useEffect(() => {
    loadTokens();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await api.createToken(label || 'External MCP Client');
    setNewToken(res.token);
    loadTokens();
  };

  const handleRevoke = async (id: number) => {
    await api.revokeToken(id);
    loadTokens();
  };

  const copyText = (key: string, val: string) => {
    navigator.clipboard.writeText(val);
    setCopied(key);
    setTimeout(() => setCopied(null), 1800);
  };

  const mcpUrl = `${window.location.origin}/mcp`;
  const claudeConfig = JSON.stringify(
    {
      mcpServers: {
        twiggy: {
          command: 'npx',
          args: ['-y', 'mcp-remote', mcpUrl, '--header', 'Authorization:${AUTH}'],
          env: { AUTH: `Bearer ${newToken || 'YOUR_TOKEN'}` },
        },
      },
    },
    null,
    2,
  );

  return (
    <div className="max-w-3xl mx-auto p-6 space-y-5">
      <div className="bg-white rounded-2xl border border-stone-200 shadow-sm p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-xl bg-twiggy-50 text-twiggy-600 flex items-center justify-center">
            <KeyRound className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-stone-900">Connect an AI Assistant (MCP)</h2>
            <p className="text-xs text-stone-500">
              Use Twiggy tools directly in Claude Desktop, Cursor, or MCP Inspector.
            </p>
          </div>
        </div>

        <div className="rounded-xl bg-stone-50 border border-stone-200 p-3 flex items-center justify-between gap-2 mb-5">
          <div className="text-xs">
            <span className="text-stone-500 font-semibold mr-2">MCP URL:</span>
            <code className="font-mono text-stone-900">{mcpUrl}</code>
          </div>
          <button
            type="button"
            onClick={() => copyText('url', mcpUrl)}
            className="text-xs font-medium text-twiggy-600 flex items-center gap-1"
          >
            {copied === 'url' ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            Copy
          </button>
        </div>

        <form onSubmit={handleCreate} className="flex gap-2 mb-4">
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Token label (e.g. Claude Desktop)"
            className="flex-1 rounded-xl border border-stone-300 px-3.5 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-twiggy-500"
          />
          <button
            type="submit"
            className="px-4 py-2 rounded-xl bg-twiggy-600 hover:bg-twiggy-700 text-white text-xs font-semibold flex items-center gap-1.5"
          >
            <Plus className="w-4 h-4" /> Create token
          </button>
        </form>

        {newToken && (
          <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 mb-5 space-y-2">
            <div className="text-xs font-bold text-emerald-900">Copy this token now (shown only once):</div>
            <div className="flex items-center gap-2">
              <code className="flex-1 text-xs font-mono bg-white border border-emerald-200 rounded-lg px-3 py-2 break-all">
                {newToken}
              </code>
              <button
                type="button"
                onClick={() => copyText('tok', newToken)}
                className="px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold"
              >
                {copied === 'tok' ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}

        <div>
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs font-bold text-stone-700">Claude Desktop Config (`mcp-remote`)</span>
            <button
              type="button"
              onClick={() => copyText('cfg', claudeConfig)}
              className="text-xs text-twiggy-600 font-medium flex items-center gap-1"
            >
              {copied === 'cfg' ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />} Copy JSON
            </button>
          </div>
          <pre className="text-[11px] font-mono bg-stone-900 text-stone-100 rounded-xl p-4 overflow-x-auto">
            {claudeConfig}
          </pre>
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-stone-200 shadow-sm p-6">
        <h3 className="text-sm font-bold text-stone-900 mb-3">Active &amp; Past Tokens</h3>
        <div className="space-y-2">
          {tokens.map((t) => (
            <div
              key={t.id}
              className="flex items-center justify-between rounded-xl border border-stone-200 px-3.5 py-2.5 text-xs"
            >
              <div>
                <div className="font-semibold text-stone-800">{t.label || 'Unnamed token'}</div>
                <div className="text-[11px] text-stone-500">
                  Expires {new Date(t.expires_at).toLocaleDateString()}
                  {t.revoked_at ? ' · Revoked' : ''}
                </div>
              </div>
              {!t.revoked_at ? (
                <button
                  type="button"
                  onClick={() => handleRevoke(t.id)}
                  className="text-red-600 hover:bg-red-50 px-2.5 py-1.5 rounded-lg flex items-center gap-1 font-medium"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Revoke
                </button>
              ) : (
                <span className="px-2 py-0.5 rounded bg-stone-100 text-stone-500 text-[10px] font-semibold">
                  REVOKED
                </span>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

