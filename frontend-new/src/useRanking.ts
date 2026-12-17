import { useEffect, type Dispatch, type SetStateAction } from "react";
import { api } from "./api";
import type { AgnesRunResponse } from "../contracts/schema";

export function useRanking(
  projectId: string,
  revision: string | undefined,
  agnesResult: AgnesRunResponse | null,
  setAgnesResult: Dispatch<SetStateAction<AgnesRunResponse | null>>,
  setReportData: Dispatch<SetStateAction<Record<string, unknown> | null>>,
) {
  useEffect(() => {
    if (agnesResult?.state !== "RUNNING") return;
    let ignore = false,
      tries = 0;
    const id = agnesResult.run_id;
    let timer: number;
    const poll = async () => {
      if (ignore) return;
      try {
        const next = await api.ranking(projectId, id);
        if (ignore) return;
        if (next.state !== "RUNNING") {
          const fresh = await api.report(projectId, revision).catch(() => null);
          if (ignore) return;
          setAgnesResult((old) =>
            old?.run_id === id ? { ...next, result: old.result } : old,
          );
          if (fresh) setReportData(fresh);
          return;
        }
      } catch {
        /* Keep the checked moves available during intermittent connection failures. */
      }
      if (++tries < 16) timer = window.setTimeout(poll, 1500);
      else if (!ignore)
        setAgnesResult((old) =>
          old?.run_id === id
            ? {
                ...old,
                state: "EXPIRED",
                stop_reason:
                  "Ranking unavailable. Verified options remain available.",
              }
            : old,
        );
    };
    timer = window.setTimeout(poll, 1000);
    return () => {
      ignore = true;
      clearTimeout(timer);
    };
  }, [agnesResult?.run_id, agnesResult?.state, projectId, revision]);
}
