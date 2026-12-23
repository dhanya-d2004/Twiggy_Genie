export type DietType = 'veg' | 'jain' | 'eggetarian' | 'nonveg';

export interface Profile {
  user_id: number;
  email: string;
  diet: DietType;
  allergens: string[];
  budget_rupees: number;
  budget_paise: number;
  city: string;
  address: string;
  lat: number;
  lng: number;
  is_eval?: boolean;
}

export interface CartItem {
  dish_id: string;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  name: string;
  qty: number;
  unit_price_rupees: number;
  unit_price_paise: number;
  line_total_rupees: number;
  line_total_paise: number;
  veg: boolean;
  contains_egg: boolean;
  jain: boolean;
  spice: number;
  allergens: string[];
  prep_min: number;
}

export interface ActiveConstraints {
  diet: DietType;
  allergens: string[];
  max_total_rupees: number | null;
  max_total_paise: number | null;
}

export interface CartResult {
  ok: boolean;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean;
  items: CartItem[];
  total_rupees: number;
  total_paise: number;
  eta_min: number | null;
  version: number;
  active_constraints: ActiveConstraints;
  warnings: string[];
  error_code?: string | null;
  message?: string | null;
}

export interface PreviewData {
  confirmation_id: string;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  items?: CartItem[];
  total_rupees: number;
  total_paise?: number;
  address?: string | null;
  eta_min?: number | null;
  expires_at?: string | null;
  high_value?: boolean;
  reconfirm_step?: boolean;
  warnings?: string[];
}

export interface ToolTrace {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: 'running' | 'done' | 'error';
  duration_ms?: number;
  summary?: string;
  error_code?: string | null;
  result?: Record<string, unknown>;
}

export interface OrderEventItem {
  status: string;
  at: string;
}

export interface OrderItem {
  dish_id: string | null;
  name: string;
  unit_price_rupees: number;
  unit_price_paise: number;
  qty: number;
}

export interface OrderDetail {
  ok: boolean;
  order_id: string;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  status: string;
  total_rupees: number;
  total_paise: number;
  address?: string | null;
  eta_at?: string | null;
  created_at?: string | null;
  items: OrderItem[];
  history: OrderEventItem[];
  error_code?: string | null;
  message?: string | null;
}

export interface OrderListItem {
  order_id: string;
  restaurant_name: string | null;
  status: string;
  total_rupees: number;
  total_paise: number;
  eta_at: string;
  created_at: string;
  item_count: number;
}

export interface TokenInfo {
  id: number;
  label: string | null;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tools?: ToolTrace[];
  preview?: PreviewData | null;
  orderEvent?: { order_id: string; status: string; total_rupees?: number; eta_at?: string } | null;
  error?: string | null;
}

export interface GroupOrderItem {
  id: number;
  guest_name: string;
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  qty: number;
  unit_price_paise: number;
  unit_price_rupees: number;
  line_total_paise: number;
  line_total_rupees: number;
  veg: boolean;
  jain: boolean;
  spice: number;
}

export interface GroupGuestBucket {
  guest_name: string;
  items: GroupOrderItem[];
  subtotal_paise: number;
  subtotal_rupees: number;
}

export interface GroupOrder {
  ok: boolean;
  group_id: string;
  title: string;
  city: string;
  status: string;
  host_diet: DietType;
  host_allergens: string[];
  expires_at: string;
  created_at?: string | null;
  item_count: number;
  total_paise: number;
  total_rupees: number;
  items: GroupOrderItem[];
  by_guest: GroupGuestBucket[];
  share_token?: string;
  share_path?: string;
}

export interface GroupMenuDish {
  dish_id: string;
  name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisines: string[];
  price_paise: number;
  price_rupees: number;
  veg: boolean;
  jain: boolean;
  spice: number;
  prep_min: number;
  rating: number;
}

