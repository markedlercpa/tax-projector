"use client";

export default function RatesBanner({ verified }: { verified: boolean | undefined }) {
  if (verified !== false) return null;
  return (
    <div className="banner">
      Rates unverified. The tax rate table has not been verified by a Partner. Results are drafts.
    </div>
  );
}
