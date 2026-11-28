import type { Metadata } from "next";

import { UploadForm } from "./upload-form";

export const metadata: Metadata = { title: "Upload policy · Vaatun Rater" };

export default function UploadPage() {
  return (
    <div className="px-5 py-8 md:px-10">
      <h1 className="text-2xl font-semibold tracking-tight">Upload policy</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Upload a motor policy PDF. Its facts are extracted and the commission rates resolved from the insurer grids.
      </p>
      <div className="mt-8 max-w-3xl">
        <UploadForm />
      </div>
    </div>
  );
}
