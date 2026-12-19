"use client";

import { useEffect, useState } from "react";
import { API_BASE_URL, api } from "./api";

export interface StreamEventMessage {
  run_id: string;
  event?: string;
  agent_role?: string;
  run_status?: string;
  step_status?: string;
  step_order?: number;
  latency_ms?: number;
  cost_usd?: number;
  approval_id?: string;
  payload_hash?: string;
  ts?: number;
}

export function useRunStream(runId: string | null, enabled: boolean, onEvent?: (evt: StreamEventMessage) => void) {
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<StreamEventMessage | null>(null);

  useEffect(() => {
    if (!runId || !enabled) {
      setConnected(false);
      return;
    }

    let es: EventSource | null = null;
    let cancelled = false;

    (async () => {
      try {
        const { ticket } = await api.createStreamTicket(runId);
        if (cancelled) return;
        es = new EventSource(`${API_BASE_URL}/api/v1/runs/${runId}/stream?ticket=${encodeURIComponent(ticket)}`);

        es.onopen = () => setConnected(true);
        es.onerror = () => setConnected(false);

        const handleMsg = (e: MessageEvent) => {
          try {
            const parsed = JSON.parse(e.data) as StreamEventMessage;
            setLastEvent(parsed);
            onEvent?.(parsed);
          } catch {
            // ignore malformed frame
          }
        };

        es.addEventListener("snapshot", handleMsg);
        es.addEventListener("run_update", handleMsg);
      } catch {
        setConnected(false);
      }
    })();

    return () => {
      cancelled = true;
      setConnected(false);
      es?.close();
    };
  }, [runId, enabled, onEvent]);

  return { connected, lastEvent };
}
