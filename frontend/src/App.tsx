import { useEffect, useState } from 'react';
import { LogOut, MessageSquare, Package, Plug, Sparkles, User, Users } from 'lucide-react';
import { api } from './api';
import { AuthScreen } from './components/AuthScreen';
import { ChatView } from './components/ChatView';
import { ConnectView } from './components/ConnectView';
import { GroupOrdersView } from './components/GroupOrdersView';
import { GuestGroupPage } from './components/GuestGroupPage';
import { OrdersView } from './components/OrdersView';
import { ProfileView } from './components/ProfileView';
import type { Profile } from './types';

type Tab = 'chat' | 'orders' | 'groups' | 'profile' | 'connect';

export default function App() {
  // Public shareable group-order link (no login required for friends!)
  const groupMatch = window.location.pathname.match(/^\/group\/([^/?#]+)/);
  if (groupMatch && groupMatch[1]) {
    return <GuestGroupPage shareToken={decodeURIComponent(groupMatch[1])} />;
  }

  const [profile, setProfile] = useState<Profile | null>(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState<Tab>('chat');
  const [cartRefreshKey, setCartRefreshKey] = useState(0);

  useEffect(() => {
    const p = window.location.pathname;
    if (p.startsWith('/orders')) setTab('orders');
    else if (p.startsWith('/group')) setTab('groups');
    else if (p.startsWith('/profile')) setTab('profile');
    else if (p.startsWith('/connect')) setTab('connect');

    api
      .me()
      .then((res) => setProfile(res))
      .catch(() => setProfile(null))
      .finally(() => setChecking(false));
  }, []);

  const navigate = (next: Tab) => {
    setTab(next);
    const pathMap: Record<Tab, string> = {
      chat: '/',
      orders: '/orders',
      groups: '/group',
      profile: '/profile',
      connect: '/connect',
    };
    window.history.pushState({}, '', pathMap[next]);
  };

  const handleLogout = async () => {
    await api.logout();
    setProfile(null);
  };

  if (checking) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-50 text-stone-500 text-sm">
        Loading Twiggy &amp; Genie…
      </div>
    );
  }

  if (!profile) {
    return <AuthScreen onAuth={(p) => setProfile(p)} />;
  }

  const navItems: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: 'chat', label: 'Genie Chat', icon: <MessageSquare className="w-4 h-4" /> },
    { id: 'groups', label: 'Groups', icon: <Users className="w-4 h-4" /> },
    { id: 'orders', label: 'Orders', icon: <Package className="w-4 h-4" /> },
    { id: 'profile', label: 'Profile', icon: <User className="w-4 h-4" /> },
    { id: 'connect', label: 'Connect Assistant', icon: <Plug className="w-4 h-4" /> },
  ];

  return (
    <div className="min-h-screen bg-stone-50 flex flex-col">
      <header className="h-16 bg-white border-b border-stone-200 px-4 sm:px-6 flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-6">
          <button
            type="button"
            onClick={() => navigate('chat')}
            className="flex items-center gap-2 font-bold text-stone-900"
          >
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-twiggy-500 to-amber-500 text-white flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </div>
            <span className="hidden sm:inline tracking-tight">Twiggy &amp; Genie</span>
          </button>

          <nav className="flex items-center gap-1">
            {navItems.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => navigate(item.id)}
                className={`px-3 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition ${
                  tab === item.id
                    ? 'bg-twiggy-50 text-twiggy-700'
                    : 'text-stone-600 hover:bg-stone-100'
                }`}
              >
                {item.icon}
                <span className="hidden md:inline">{item.label}</span>
              </button>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 text-[11px] font-semibold capitalize">
            {profile.diet} · {profile.city}
          </span>
          <button
            type="button"
            onClick={handleLogout}
            className="p-2 rounded-xl text-stone-500 hover:text-stone-800 hover:bg-stone-100 transition"
            title="Log out"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </header>

      <main className="flex-1">
        <div className={tab === 'chat' ? '' : 'hidden'}>
          <ChatView profile={profile} cartRefreshKey={cartRefreshKey} />
        </div>
        {tab === 'groups' && (
          <GroupOrdersView
            onMerged={() => {
              setCartRefreshKey((k) => k + 1);
              navigate('chat');
            }}
          />
        )}
        {tab === 'orders' && <OrdersView />}
        {tab === 'profile' && <ProfileView profile={profile} onUpdated={(p) => setProfile(p)} />}
        {tab === 'connect' && <ConnectView />}
      </main>
    </div>
  );
}

