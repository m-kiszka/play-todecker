import { ButtonItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { toaster } from "@decky/api";
import qrcode from "qrcode-generator";
import { useCallback, useEffect, useMemo, useState } from "react";

import { askConfirm } from "./FormModal";
import {
  ActionResult,
  GuestDevice,
  InvitesStatus,
  cancelInvite,
  createInvite,
  forgetInviteSetup,
  getInvitesStatus,
  removeGuest,
  startInviteSetup,
  stopInviteSetup,
} from "./backend";

const POLL_MS = 2000;

const wrap = { wordBreak: "break-all" as const, overflowWrap: "anywhere" as const };

function qrDataUrl(text: string): string {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  return qr.createDataURL(4, 2);
}

function formatLeft(seconds: number): string {
  if (seconds <= 0) return "expired";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return h > 0 ? `${h} h ${m} min` : m > 0 ? `${m} min` : "less than a minute";
}

function guestState(g: GuestDevice): string {
  if (!g.online) return "Offline";
  switch (g.connection) {
    case "direct":
      return "Online: Direct - Good quality";
    case "relay":
      return "Online: Relay - Poor quality";
    case "peer-relay":
      return "Online: Peer relay - May stutter";
    default:
      return "Online: Idle";
  }
}

function useInvitesStatus(): [InvitesStatus | null, string, () => Promise<void>] {
  const [status, setStatus] = useState<InvitesStatus | null>(null);
  const [callError, setCallError] = useState("");
  const refresh = useCallback(async () => {
    try {
      const s = await getInvitesStatus();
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

function InviteQr({ link }: { link: string }) {
  const src = useMemo(() => qrDataUrl(link), [link]);
  return (
    <div style={{ display: "flex", justifyContent: "center", padding: "8px 0" }}>
      <img src={src} style={{ width: 220, height: 220, imageRendering: "pixelated", background: "white" }} />
    </div>
  );
}

export function InvitesSection({ hosting }: { hosting: boolean }) {
  const [status, callError, refresh] = useInvitesStatus();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);
  const [showLink, setShowLink] = useState(false);

  const act = useCallback(
    async (action: () => Promise<ActionResult>, toast = false) => {
      setBusy(true);
      setResult(null);
      try {
        const r = await action();
        setResult(r);
        if (toast) toaster.toast({ title: r.ok ? "PlayTogedeck" : "PlayTogedeck: Error", body: r.message });
        await refresh();
      } finally {
        setBusy(false);
      }
    },
    [refresh],
  );

  const remove = useCallback(
    async (g: GuestDevice) => {
      const yes = await askConfirm(
        "Remove guest?",
        `"${g.name}" will be removed from your Tailscale network and unpaired, and needs a new invite to play again.`,
        "Remove",
      );
      if (yes) await act(() => removeGuest(g.id), true);
    },
    [act],
  );

  if (status === null || status.error) {
    const problem = callError || status?.error || "";
    return (
      <PanelSection title="Guests">
        <PanelSectionRow>
          <Field label="Invites" description={problem ? `Error: ${problem}` : undefined}>
            {problem ? "Error" : "Checking…"}
          </Field>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const invite = status.invites[0];
  const direct = status.mode === "direct";
  const ready = direct || (status.configured && !status.setup.active);
  const inviteHint = !hosting
    ? "Start hosting first."
    : status.can_invite
      ? "Creates a link valid for 15 minutes, usable once."
      : direct
        ? status.direct?.problem || "Checking your router…"
        : "Tailscale on the Deck must be connected.";

  return (
    <PanelSection title="Guests">
      {direct && hosting && (
        <PanelSectionRow>
          {status.direct?.ready ? (
            <Field label="Internet address" description="Ports are open on your router. Friends connect to this address.">
              {status.direct.public_ip}
            </Field>
          ) : (
            <Field label="Router" description={status.direct?.problem || "Checking your router…"} />
          )}
        </PanelSectionRow>
      )}

      {!direct && !status.configured && !status.setup.active && (
        <>
          <PanelSectionRow>
            <Field
              label="Invites"
              description="One-time setup: Give the plugin access to your Tailscale account so it can create invite links."
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => act(startInviteSetup)}>
              Set up invites
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}

      {!direct && status.setup.active && (
        <>
          <PanelSectionRow>
            <Field
              label="Setup"
              description={`On a PC in your home network open the address below and enter the code. Closes in ${formatLeft(
                status.setup.seconds_left,
              )}.`}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <div style={{ padding: "4px 0 8px", ...wrap }}>
              <div style={{ fontSize: "1.2em" }}>{status.setup.url || "No network address"}</div>
              <div style={{ fontSize: "1.6em", fontFamily: "monospace", marginTop: 4 }}>
                Code: {status.setup.code}
              </div>
            </div>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => act(stopInviteSetup)}>
              Close setup
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}

      {ready && (
        <>
          {!invite && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={busy || !hosting || !status.can_invite}
                onClick={() => act(createInvite)}
                description={inviteHint}
              >
                Invite a guest
              </ButtonItem>
            </PanelSectionRow>
          )}

          {invite && (
            <>
              <PanelSectionRow>
                <Field
                  label="Invite"
                  description={`Scan with your phone and send the link to your friend. Valid for ${formatLeft(
                    invite.expires_in,
                  )}, works once.`}
                />
              </PanelSectionRow>
              <PanelSectionRow>
                <InviteQr link={invite.link} />
              </PanelSectionRow>
              <PanelSectionRow>
                <ButtonItem layout="below" onClick={() => setShowLink(!showLink)}>
                  {showLink ? "Hide link" : "Show link"}
                </ButtonItem>
              </PanelSectionRow>
              {showLink && (
                <PanelSectionRow>
                  <div style={{ padding: "4px 0 8px", fontFamily: "monospace", fontSize: "0.85em", ...wrap }}>
                    {invite.link}
                  </div>
                </PanelSectionRow>
              )}
              <PanelSectionRow>
                <ButtonItem layout="below" disabled={busy} onClick={() => act(() => cancelInvite(invite.id))}>
                  Cancel invite
                </ButtonItem>
              </PanelSectionRow>
            </>
          )}

          {status.last_event && (
            <PanelSectionRow>
              <Field label="Last guest" description={status.last_event} />
            </PanelSectionRow>
          )}

          {status.guests.map((g) => (
            <PanelSectionRow key={g.id}>
              <ButtonItem layout="below" disabled={busy} onClick={() => remove(g)} description={guestState(g)}>
                {`Remove ${g.name}`}
              </ButtonItem>
            </PanelSectionRow>
          ))}

          {!direct && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              onClick={async () => {
                const yes = await askConfirm(
                  "Forget Tailscale API access?",
                  "Removes the OAuth client from the Deck. Existing guests keep working; you need the setup again to create invites.",
                  "Forget",
                );
                if (yes) await act(forgetInviteSetup, true);
              }}
            >
              Forget API access
            </ButtonItem>
          </PanelSectionRow>
          )}
        </>
      )}

      {result && !result.ok && (
        <PanelSectionRow>
          <Field label="Error" description={result.message} />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
