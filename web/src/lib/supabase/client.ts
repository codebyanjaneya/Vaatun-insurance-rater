import { createBrowserClient } from "@supabase/ssr";

import { env } from "@/lib/env";

/** Browser Supabase client (session kept in cookies so server components and the proxy see it too). */
export function createClient() {
  return createBrowserClient(env.supabaseUrl, env.supabaseKey);
}
