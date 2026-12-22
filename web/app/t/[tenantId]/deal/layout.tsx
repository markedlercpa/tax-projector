"use client";

import { useParams } from "next/navigation";
import { useState } from "react";
import { AssistantChat } from "@/components/plan/AssistantPanel";

const STARTERS = [
  "Summarize where this deal stands and the open items.",
  "Which diligence requests are overdue or still outstanding?",
  "Walk me from the headline price to cash at close.",
  "Add the standard diligence request list.",
];

export default function DealLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { tenantId } = useParams<{ tenantId: string }>();
  const [version, setVersion] = useState(0);
  return (
    <>
      <div key={version}>{children}</div>
      <AssistantChat
        url={`/t/${tenantId}/assistant`}
        title="Deal assistant"
        subject="deal"
        starters={STARTERS}
        intro="Ask about this deal, or ask for changes: stage and dates, terms, NWC, diligence requests, deal QofE adjustments, valuation marks and snapshots. Attach an LOI, CIM or financials to work from it."
        onApplied={() => setVersion((v) => v + 1)}
      />
    </>
  );
}
