import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { definePlugin, toaster } from "@decky/api";
import { useCallback, useEffect, useState } from "react";
import { FaGamepad } from "react-icons/fa";

import { askConfirm, askForm } from "./FormModal";
import { InvitesSection } from "./InvitesSection";
import { TailscaleSection } from "./TailscaleSection";
import {
  ActionResult,
  Credentials,
  HostState,
  HostStatus,
  PairedClient,
  cancelPairing,
  downloadEngine,
  getCredentials,
  getStatus,
  listClients,
  pairGuest,
  setCredentials,
  setMaxBitrate,
  setConnectionMode,
  ConnectionMode,
  startHosting,
  stopHosting,
  unpairClient,
} from "./backend";

const POLL_MS = 1000;

const STATE_LABEL: Record<HostState, string> = {
  idle: "Not hosting",
  installing: "Downloading Sunshine…",
  starting: "Starting…",
  running: "Hosting",
  stopping: "Stopping…",
  error: "Error",
};

function useHostStatus(): [HostStatus | null, (s: HostStatus) => void] {
  const [status, setStatus] = useState<HostStatus | null>(null);

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const s = await getStatus();
        // Skip identical updates so the panel does not re-render every second.
        if (alive) setStatus((prev) => (JSON.stringify(prev) === JSON.stringify(s) ? prev : s));
      } catch {
        // Backend not ready yet; try again on the next tick.
      }
    };
    poll();
    const timer = setInterval(poll, POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  return [status, setStatus];
}

// The modal closes the Quick Access Menu, so results are also shown as a toast.
function notify(result: ActionResult) {
  toaster.toast({ title: result.ok ? "PlayTogedeck" : "PlayTogedeck: Error", body: result.message, duration: 8000 });
}

function ResultRow({ result }: { result: ActionResult | null }) {
  if (!result) return null;
  return (
    <PanelSectionRow>
      <Field label={result.ok ? "Done" : "Error"} description={result.message} />
    </PanelSectionRow>
  );
}

function PairingSection({ onPaired }: { onPaired: () => void }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);

  const pair = useCallback(async () => {
    const values = await askForm({
      title: "Pair a guest",
      description: "Type the 4-digit PIN that Moonlight shows on the guest's PC.",
      okText: "Pair",
      fields: [
        { key: "pin", label: "PIN from Moonlight", filter: (v) => v.replace(/\D/g, "").slice(0, 4) },
        { key: "name", label: "Guest name (optional)", filter: (v) => v.slice(0, 32) },
      ],
      isValid: (v) => v.pin.length === 4,
    });
    if (!values) return;
    setBusy(true);
    setResult(null);
    try {
      const r = await pairGuest(values.pin, values.name.trim() || "Guest");
      setResult(r);
      notify(r);
      if (r.ok) onPaired();
    } finally {
      setBusy(false);
    }
  }, [onPaired]);

  const cancel = useCallback(async () => {
    setBusy(true);
    try {
      setResult(await cancelPairing());
    } finally {
      setBusy(false);
    }
  }, []);

  return (
    <PanelSection title="Pair a guest">
      <PanelSectionRow>
        <Field
          label="How"
          description="In Moonlight on the guest's PC, add this Deck and open it. Then press Enter PIN here."
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={pair}>
          {busy ? "Pairing…" : "Enter PIN"}
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={busy}
          onClick={cancel}
          description="Use when Moonlight says a pairing session already exists (error 409)."
        >
          Cancel waiting pairing
        </ButtonItem>
      </PanelSectionRow>
      <ResultRow result={result} />
    </PanelSection>
  );
}

const DEVICES_POLL_MS = 5000;

function DevicesSection({ version }: { version: number }) {
  const [clients, setClients] = useState<PairedClient[] | null>(null);
  const [result, setResult] = useState<ActionResult | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await listClients();
    // Skip re-renders when nothing changed (this also runs on a timer).
    setClients((old) => (JSON.stringify(old) === JSON.stringify(r.clients) ? old : r.clients));
    setResult((old) => (r.ok ? null : JSON.stringify(old) === JSON.stringify(r) ? old : r));
  }, []);

  useEffect(() => {
    load();
    // Guests are paired automatically in the background, so keep the list fresh while the panel is open.
    const timer = setInterval(load, DEVICES_POLL_MS);
    return () => clearInterval(timer);
  }, [load, version]);

  const remove = useCallback(
    async (client: PairedClient) => {
      const yes = await askConfirm(
        "Remove device?",
        `"${client.name}" will not be able to connect until it pairs again.`,
        "Remove",
      );
      if (!yes) return;
      setBusy(true);
      try {
        const r = await unpairClient(client.uuid);
        setResult(r);
        notify(r);
        await load();
      } finally {
        setBusy(false);
      }
    },
    [load],
  );

  return (
    <PanelSection title="Paired devices">
      {clients !== null && clients.length === 0 && (
        <PanelSectionRow>
          <Field label="None yet" description="Devices appear here after pairing." />
        </PanelSectionRow>
      )}
      {(clients ?? []).map((c) => (
        <PanelSectionRow key={c.uuid}>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={() => remove(c)}
            description={c.enabled ? undefined : "Disabled in Sunshine"}
          >
            {`Remove ${c.name}`}
          </ButtonItem>
        </PanelSectionRow>
      ))}
      <ResultRow result={result} />
    </PanelSection>
  );
}

function LoginSection({ webUiUrl }: { webUiUrl: string }) {
  const [creds, setCreds] = useState<Credentials | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);

  const toggleShow = useCallback(async () => {
    setCreds(creds ? null : await getCredentials());
  }, [creds]);

  const change = useCallback(async () => {
    const current = await getCredentials();
    const values = await askForm({
      title: "Sunshine login",
      description: "User: letters, digits, '.', '_' or '-'. Password: 4+ characters, no spaces.",
      okText: "Save",
      fields: [
        { key: "username", label: "User", initial: current.username || "deck" },
        { key: "password", label: "Password", password: true },
      ],
      isValid: (v) => v.username.trim().length > 0 && v.password.length >= 4,
    });
    if (!values) return;
    setBusy(true);
    try {
      const r = await setCredentials(values.username.trim(), values.password);
      setResult(r);
      notify(r);
      if (r.ok && creds) setCreds(await getCredentials());
    } finally {
      setBusy(false);
    }
  }, [creds]);

  return (
    <PanelSection title="Sunshine login">
      <PanelSectionRow>
        <Field
          label="Web UI"
          description={
            webUiUrl
              ? `Only needed for advanced settings: ${webUiUrl}`
              : "Only needed for advanced settings."
          }
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={toggleShow}>
          {creds ? "Hide login" : "Show login"}
        </ButtonItem>
      </PanelSectionRow>
      {creds && (
        <PanelSectionRow>
          <Field
            label="Login"
            description={
              creds.username
                ? `User: ${creds.username}, password: ${creds.password}`
                : "Not created yet (made on first start)."
            }
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={change}>
          {busy ? "Saving…" : "Change login"}
        </ButtonItem>
      </PanelSectionRow>
      <ResultRow result={result} />
    </PanelSection>
  );
}

function Content() {
  const [status, setStatus] = useHostStatus();
  const [busy, setBusy] = useState(false);
  const [devicesVersion, setDevicesVersion] = useState(0);
  const bumpDevices = useCallback(() => setDevicesVersion((v) => v + 1), []);

  const run = useCallback(
    async (action: () => Promise<HostStatus>) => {
      setBusy(true);
      try {
        setStatus(await action());
      } finally {
        setBusy(false);
      }
    },
    [setStatus],
  );

  if (status === null) {
    return (
      <PanelSection>
        <PanelSectionRow>
          <Field label="Status">Loading…</Field>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const changeBitrate = async (mbps: number) => {
    if (mbps === status.max_bitrate_mbps) return;
    if (status.state === "running" && status.guests_connected > 0) {
      const yes = await askConfirm(
        "Change max bitrate?",
        "Sunshine restarts to apply it: your friend's stream stops and they press Play again.",
        "Change",
      );
      if (!yes) return;
    }
    setBusy(true);
    try {
      notify(await setMaxBitrate(mbps));
      setStatus(await getStatus());
    } finally {
      setBusy(false);
    }
  };

  const changeConnection = async (mode: ConnectionMode) => {
    if (mode === status.connection_mode) return;
    const yes = await askConfirm(
      "Change connection?",
      mode === "direct"
        ? "Friends will connect straight to your public IP; your router opens the ports while you host. Open invites are cancelled and friends who joined through Tailscale need a new invite."
        : "Friends will join through your Tailscale network. Open invites are cancelled and friends who connected directly need a new invite.",
      "Change",
    );
    if (!yes) return;
    setBusy(true);
    try {
      notify(await setConnectionMode(mode));
      setStatus(await getStatus());
    } finally {
      setBusy(false);
    }
  };

  const isActive = ["starting", "running"].includes(status.state);
  const isTransitioning = ["installing", "starting", "stopping"].includes(status.state);
  const stateText =
    status.state === "installing"
      ? `${STATE_LABEL.installing} ${Math.round(status.install_progress * 100)}%`
      : STATE_LABEL[status.state];

  return (
    <>
      <PanelSection title="Hosting">
        {!status.engine_installed && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy || isTransitioning}
              onClick={() => run(downloadEngine)}
            >
              Download Sunshine (~40 MB)
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy || isTransitioning || (!isActive && !status.engine_installed)}
            onClick={() => run(isActive ? stopHosting : startHosting)}
          >
            {isActive ? "Stop hosting" : "Start hosting"}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field label="Status">{stateText}</Field>
        </PanelSectionRow>
        {status.state === "running" && (
          <PanelSectionRow>
            <Field label="Guest">
              {status.guests_connected > 0
                ? status.guests_connected > 1
                  ? `${status.guests_connected} connected`
                  : "Connected"
                : "Not connected"}
            </Field>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <DropdownItem
            label="Max bitrate"
            description="For playing over the internet pick about half of your upload speed: the stream uses more than the video bitrate."
            disabled={busy || isTransitioning}
            rgOptions={status.bitrate_choices_mbps.map((mbps) => ({
              data: mbps,
              label: mbps === 0 ? "No limit" : `${mbps} Mbps`,
            }))}
            selectedOption={status.max_bitrate_mbps}
            onChange={(option) => changeBitrate(option.data as number)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Connection"
            description={
              status.connection_mode === "direct"
                ? "Friends connect straight to your public IP. Needs a router with UPnP."
                : "Friends join through your Tailscale network."
            }
            disabled={busy || isTransitioning}
            rgOptions={[
              { data: "tailscale", label: "Tailscale" },
              { data: "direct", label: "Direct (public IP)" },
            ]}
            selectedOption={status.connection_mode}
            onChange={(option) => changeConnection(option.data as ConnectionMode)}
          />
        </PanelSectionRow>
        {status.error && (
          <PanelSectionRow>
            <Field label="Error" description={status.error} />
          </PanelSectionRow>
        )}
      </PanelSection>

      {status.state === "running" && (
        <>
          <PairingSection onPaired={bumpDevices} />
          <DevicesSection version={devicesVersion} />
        </>
      )}

      {status.connection_mode === "tailscale" && <TailscaleSection hosting={status.state === "running"} />}

      <InvitesSection hosting={status.state === "running"} />

      <LoginSection webUiUrl={status.state === "running" ? status.web_ui_url : ""} />

      <PanelSection>
        <PanelSectionRow>
          <Field
            label="Engine"
            description={status.engine_installed ? "Downloaded" : "Not downloaded yet"}
          >
            Sunshine {status.engine_version}
          </Field>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: "PlayTogedeck",
  titleView: <div className={staticClasses.Title}>PlayTogedeck</div>,
  content: <Content />,
  icon: <FaGamepad />,
}));
