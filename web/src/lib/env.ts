// Public, browser-safe configuration only. The Supabase publishable (anon) key is designed to be public and is
// constrained by row-level security; service-role / secret keys must never appear in this app.
function required(name: string, value: string | undefined): string {
  if (!value) {
    throw new Error(`Missing environment variable ${name}. Copy web/.env.example to web/.env.local and fill it in.`);
  }
  return value;
}

export const env = {
  supabaseUrl: required("NEXT_PUBLIC_SUPABASE_URL", process.env.NEXT_PUBLIC_SUPABASE_URL),
  supabaseKey: required("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY),
  apiBaseUrl: required("NEXT_PUBLIC_API_BASE_URL", process.env.NEXT_PUBLIC_API_BASE_URL).replace(/\/+$/, ""),
  // AGPL-3.0: where users of this deployment can obtain its source (shown on the public /license page)
  sourceCodeUrl: process.env.NEXT_PUBLIC_SOURCE_CODE_URL ?? "",
};
