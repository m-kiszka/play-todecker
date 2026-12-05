import { ButtonItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useCallback, useEffect, useState } from "react";

import {
  ActionResult,
  PeerConnection,
  TailscaleStatus,
  downloadTailscale,
  getTailscaleStatus,
  tailscaleLogin,
  tailscaleLogout,
} from "./backend";

const POLL_MS = 2000;

const CONNECTION_LABEL: Record<PeerConnection, string> = {
  direct: "Direct: good for streaming",
  "peer-relay": "Through a peer relay: may stutter",
  relay: "Through a Tailscale relay (DERP): too slow for streaming",
  idle: "Online, no traffic yet",
};

const STATE_LABEL: Record<string, string> = {
  Running: "Connected",
  NeedsLogin: "Not logged in",
  NeedsMachineAuth: "Waiting for approval in the Tailscale admin console",
  Starting: "Connecting…",
  Stopped: "Stopped",
  NoState: "Starting…",
};

function useTailscaleStatus(): [TailscaleStatus | null, string, () => Promise<void>] {
  const [status, setStatus] = useState<TailscaleStatus | null>(null);
  const [callError, setCallError] = useState("");
  const refresh = useCallback(async () => {
    try {
      const s = await getTailscaleStatus();
      setStatus((prev) => (JSON.stringify(prev) === JSON.stringify(s) ? prev : s));
      setCallError("");
    } catch (e) {
      setCallError(String(e));
    }
  }, []);
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [refresh]);
  return [status, callError, refresh];
}

export function TailscaleSection({ hosting }: { hosting: boolean }) {
  const [status, callError, refresh] = useTailscaleStatus();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);

  const act = useCallback(
    async (action: () => Promise<unknown>) => {
      setBusy(true);
      setResult(null);
      try {
        const r = await action();
        if (r && typeof r === "object" && "ok" in r && "message" in r) setResult(r as ActionResult);
        await refresh();
      } finally {
        setBusy(false);
      }
    },
    [refresh],
  );

  if (status === null || status.mode === "unknown" || !status.peers) {
    const problem = callError || status?.error || "";
    return (
      <PanelSection title="Internet (Tailscale)">
        <PanelSectionRow>
          <Field label="Tailscale" description={problem ? `Problem: ${problem}` : undefined}>
            {problem ? "Error" : "Checking…"}
          </Field>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const managed = status.mode === "managed";
  const loggedIn = status.backend_state === "Running";
  const stateText = !status.running
    ? hosting
      ? "Not running"
      : "Starts together with hosting"
    : STATE_LABEL[status.backend_state] ?? (status.backend_state || "Unknown");

  return (
    <PanelSection title="Internet (Tailscale)">
      <PanelSectionRow>
        <Field
          label="Tailscale"
          description={
            managed
              ? `Managed by PlayTodecker (${status.version})`
              : "Using the Tailscale already installed on this Deck"
          }
        >
          {stateText}
        </Field>
      </PanelSectionRow>

      {managed && !status.installed && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy || status.installing} onClick={() => act(downloadTailscale)}>
            {status.installing
              ? `Downloading Tailscale… ${Math.round(status.install_progress * 100)}%`
              : "Download Tailscale (~40 MB)"}
          </ButtonItem>
        </PanelSectionRow>
      )}

      {status.ipv4 && (
        <PanelSectionRow>
          <Field label="Deck address" description="The guest adds this address in Moonlight.">
            {status.ipv4}
          </Field>
        </PanelSectionRow>
      )}

      {managed && status.installed && status.running && !loggedIn && !status.login_url && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={() => act(tailscaleLogin)}>
            Log in to Tailscale
          </ButtonItem>
        </PanelSectionRow>
      )}

      {managed && status.login_url && !loggedIn && (
        <>
          <PanelSectionRow>
            <Field label="Log in" description={`Scan with your phone or open: ${status.login_url}`} />
          </PanelSectionRow>
          {status.login_qr && (
            <PanelSectionRow>
              <div style={{ display: "flex", justifyContent: "center", padding: "8px 0" }}>
                <img
                  src={status.login_qr}
                  style={{ width: 200, height: 200, imageRendering: "pixelated", background: "white", padding: 8 }}
                />
              </div>
            </PanelSectionRow>
          )}
        </>
      )}

      {!managed && status.backend_state === "NeedsLogin" && (
        <PanelSectionRow>
          <Field label="Not logged in" description="Log in with the Tailscale installation on this Deck." />
        </PanelSectionRow>
      )}

      {loggedIn &&
        status.peers.slice(0, 6).map((p) => (
          <PanelSectionRow key={p.name}>
            <Field label={p.name} description={CONNECTION_LABEL[p.connection]} />
          </PanelSectionRow>
        ))}

      {managed && loggedIn && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={() => act(tailscaleLogout)}>
            Log out of Tailscale
          </ButtonItem>
        </PanelSectionRow>
      )}

      {status.error && (
        <PanelSectionRow>
          <Field label="Problem" description={status.error} />
        </PanelSectionRow>
      )}
      {result && !result.ok && (
        <PanelSectionRow>
          <Field label="Problem" description={result.message} />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
