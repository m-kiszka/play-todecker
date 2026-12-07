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
  direct: "Direct - Good quality",
  "peer-relay": "Peer relay - May stutter",
  relay: "Relay - Poor quality",
  idle: "Online - Idle",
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

/** Splits https://login.tailscale.com/a/<code> into the fixed part and a code that is easy to type. */
function splitLoginUrl(url: string): { base: string; code: string } | null {
  const m = url.match(/^https?:\/\/(login\.tailscale\.com\/a\/)([A-Za-z0-9]+)\/?$/);
  return m ? { base: m[1], code: m[2] } : null;
}

function groupCode(code: string): string {
  return code.replace(/(.{4})(?=.)/g, "$1 ");
}

function LoginInstructions({ url, qr }: { url: string; qr: string }) {
  const parts = splitLoginUrl(url);
  const wrap = { wordBreak: "break-all" as const, overflowWrap: "anywhere" as const };
  return (
    <>
      <PanelSectionRow>
        <Field
          label="Log in"
          description="Scan the QR code with your phone, or open the address below on any computer."
        />
      </PanelSectionRow>
      {parts ? (
        <PanelSectionRow>
          <div style={{ padding: "4px 0 8px", ...wrap }}>
            <div style={{ opacity: 0.8 }}>{parts.base}</div>
            <div style={{ fontSize: "1.6em", fontFamily: "monospace", letterSpacing: "0.05em", marginTop: 4 }}>
              {groupCode(parts.code)}
            </div>
            <div style={{ opacity: 0.6, fontSize: "0.85em", marginTop: 4 }}>
              Type it without spaces, e.g. {parts.base}
              {parts.code.slice(0, 4)}…
            </div>
          </div>
        </PanelSectionRow>
      ) : (
        <PanelSectionRow>
          <div style={{ padding: "4px 0 8px", ...wrap }}>{url}</div>
        </PanelSectionRow>
      )}
      {qr && (
        <PanelSectionRow>
          <div style={{ display: "flex", justifyContent: "center", padding: "8px 0" }}>
            <img
              src={qr}
              style={{ width: 200, height: 200, imageRendering: "pixelated", background: "white", padding: 8 }}
            />
          </div>
        </PanelSectionRow>
      )}
    </>
  );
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
        <LoginInstructions url={status.login_url} qr={status.login_qr} />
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
