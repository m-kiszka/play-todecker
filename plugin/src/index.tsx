import { ButtonItem, Field, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { definePlugin } from "@decky/api";
import { useCallback, useEffect, useState } from "react";
import { FaGamepad } from "react-icons/fa";

import {
  Credentials,
  HostState,
  HostStatus,
  getCredentials,
  getStatus,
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

function Content() {
  const [status, setStatus] = useHostStatus();
  const [busy, setBusy] = useState(false);
  const [creds, setCreds] = useState<Credentials | null>(null);

  const isActive = status !== null && ["installing", "starting", "running"].includes(status.state);
  const isTransitioning = status !== null && ["installing", "starting", "stopping"].includes(status.state);

  const toggleHosting = useCallback(async () => {
    setBusy(true);
    try {
      setStatus(isActive ? await stopHosting() : await startHosting());
    } finally {
      setBusy(false);
    }
  }, [isActive, setStatus]);

  const toggleCredentials = useCallback(async () => {
    setCreds(creds ? null : await getCredentials());
  }, [creds]);

  if (status === null) {
    return (
      <PanelSection>
        <PanelSectionRow>
          <Field label="Status">Loading…</Field>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const stateText =
    status.state === "installing"
      ? `${STATE_LABEL.installing} ${Math.round(status.install_progress * 100)}%`
      : STATE_LABEL[status.state];

  return (
    <>
      <PanelSection title="Hosting">
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy || isTransitioning} onClick={toggleHosting}>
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

      {status.state === "running" && (
        <PanelSection title="Pairing (temporary)">
          <PanelSectionRow>
            <Field
              label="Sunshine web UI"
              description="Open on a PC in the same network, then enter the guest's PIN in the PIN tab."
            >
              {status.web_ui_url}
            </Field>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={toggleCredentials}>
              {creds ? "Hide login" : "Show login"}
            </ButtonItem>
          </PanelSectionRow>
          {creds && (
            <PanelSectionRow>
              <Field label="Login" description={`Password: ${creds.password}`}>
                {creds.username}
              </Field>
            </PanelSectionRow>
          )}
        </PanelSection>
      )}

      <PanelSection>
        <PanelSectionRow>
          <Field label="Engine" description={status.engine_installed ? "Ready" : "Downloaded on first start"}>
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
