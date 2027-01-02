import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useOnboardingSummary } from "@/api/queries";
import { qk } from "@/api/queryClient";

export function OnboardingBanner() {
  const qc = useQueryClient();
  const { data } = useOnboardingSummary();
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: qk.onboardingSummary });
  }, [qc, data?.tradingMode]);
  if (!data || data.completed) return null;
  return (
    <div className="mb-4 rounded-md border border-amber/30 bg-amber-soft px-4 py-2.5 text-xs text-amber">
      当前 {data.tradingMode} 尚未完成首次启动向导。
      <Link className="ml-2 font-semibold underline" to="/onboarding">
        前往 /onboarding
      </Link>
    </div>
  );
}
