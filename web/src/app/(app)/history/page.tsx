import type { Metadata } from "next";

import { History } from "./history";

export const metadata: Metadata = { title: "Policy history · Vaatun Rater" };

export default function HistoryPage() {
  return <History />;
}
