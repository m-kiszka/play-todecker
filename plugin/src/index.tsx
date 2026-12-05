import { ButtonItem, Field, PanelSection, PanelSectionRow, TextField, staticClasses } from "@decky/ui";
import { definePlugin } from "@decky/api";
import { useCallback, useEffect, useState } from "react";
import { FaGamepad } from "react-icons/fa";

import {
  ActionResult,
  Credentials,
  HostState,
  HostStatus,
  downloadEngine,
  getCredentials,
  getStatus,
  pairGuest,
  setCredentials,
  startHosting,
  stopHosting,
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
        if (alive) setStatus(s);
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

function ResultRow({ result }: { result: ActionResult | null }) {
  if (!result) return null;
  return (
    <PanelSectionRow>
      <Field label={result.ok ? "Done" : "Problem"} description={result.message} />
    </PanelSectionRow>
  );
}

function PairingSection() {
  const [pin, setPin] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);

  const pair = useCallback(async () => {
    setBusy(true);
    setResult(null);
    try {
      const r = await pairGuest(pin.trim(), name.trim() || "Guest");
      setResult(r);
      if (r.ok) setPin("");
    } finally {
      setBusy(false);
    }
  }, [pin, name]);

  return (
    <PanelSection title="Pair a guest">
      <PanelSectionRow>
        <Field
          label="How"
          description="In Moonlight on the guest's PC, add this Deck and open it. Type the 4-digit PIN Moonlight shows here."
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField
          label="PIN from Moonlight"
          value={pin}
          mustBeNumeric
          onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField
          label="Guest name (optional)"
          value={name}
          onChange={(e) => setName(e.target.value.slice(0, 32))}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || pin.trim().length !== 4} onClick={pair}>
          {busy ? "Pairing…" : "Pair"}
        </ButtonItem>
      </PanelSectionRow>
      <ResultRow result={result} />
    </PanelSection>
  );
}

function LoginSection({ webUiUrl }: { webUiUrl: string }) {
  const [creds, setCreds] = useState<Credentials | null>(null);
  const [editing, setEditing] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);

  const toggleShow = useCallback(async () => {
    setCreds(creds ? null : await getCredentials());
  }, [creds]);

  const startEditing = useCallback(async () => {
    const current = await getCredentials();
    setUsername(current.username || "deck");
    setPassword("");
    setResult(null);
    setEditing(true);
  }, []);

  const save = useCallback(async () => {
    setBusy(true);
    try {
      const r = await setCredentials(username.trim(), password);
      setResult(r);
      if (r.ok) {
        setEditing(false);
        setPassword("");
        if (creds) setCreds(await getCredentials());
      }
    } finally {
      setBusy(false);
    }
  }, [username, password, creds]);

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
            description={creds.username ? `User: ${creds.username}, password: ${creds.password}` : "Not created yet (made on first start)."}
          />
        </PanelSectionRow>
      )}
      {!editing && (
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={startEditing}>
            Change login
          </ButtonItem>
        </PanelSectionRow>
      )}
      {editing && (
        <>
          <PanelSectionRow>
            <TextField label="User" value={username} onChange={(e) => setUsername(e.target.value)} />
          </PanelSectionRow>
          <PanelSectionRow>
            <TextField
              label="Password (4+ characters)"
              value={password}
              bIsPassword
              onChange={(e) => setPassword(e.target.value)}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={save}>
              {busy ? "Saving…" : "Save login"}
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => setEditing(false)}>
              Cancel
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
      <ResultRow result={result} />
    </PanelSection>
  );
}

function Content() {
  const [status, setStatus] = useHostStatus();
  const [busy, setBusy] = useState(false);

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
        {status.error && (
          <PanelSectionRow>
            <Field label="Problem" description={status.error} />
          </PanelSectionRow>
        )}
      </PanelSection>

      {status.state === "running" && <PairingSection />}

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
  name: "PlayTodecker",
  titleView: <div className={staticClasses.Title}>PlayTodecker</div>,
  content: <Content />,
  icon: <FaGamepad />,
}));
