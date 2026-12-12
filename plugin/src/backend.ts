import { callable } from "@decky/api";

export type HostState = "idle" | "installing" | "starting" | "running" | "stopping" | "error";

export interface HostStatus {
  state: HostState;
  error: string;
  engine_installed: boolean;
  engine_version: string;
  install_progress: number;
  lan_ip: string;
  web_ui_url: string;
  guests_connected: number;
  max_bitrate_mbps: number; // 0 = no cap
  bitrate_choices_mbps: number[];
  connection_mode: ConnectionMode;
}

export type ConnectionMode = "tailscale" | "direct";

export interface Credentials {
  username: string;
  password: string;
}

export const getStatus = callable<[], HostStatus>("get_status");
export const startHosting = callable<[], HostStatus>("start_hosting");
export const stopHosting = callable<[], HostStatus>("stop_hosting");
export const getCredentials = callable<[], Credentials>("get_credentials");

export interface ActionResult {
  ok: boolean;
  message: string;
}

export const downloadEngine = callable<[], HostStatus>("download_engine");
export const setMaxBitrate = callable<[mbps: number], ActionResult>("set_max_bitrate");
export const setConnectionMode = callable<[mode: ConnectionMode], ActionResult>("set_connection_mode");
export const setCredentials = callable<[username: string, password: string], ActionResult>("set_credentials");
export const pairGuest = callable<[pin: string, name: string], ActionResult>("pair_guest");

export interface PairedClient {
  uuid: string;
  name: string;
  enabled: boolean;
}

export interface ClientsResult extends ActionResult {
  clients: PairedClient[];
}

export const cancelPairing = callable<[], ActionResult>("cancel_pairing");
export const listClients = callable<[], ClientsResult>("list_clients");
export const unpairClient = callable<[uuid: string], ActionResult>("unpair_client");

export type PeerConnection = "direct" | "peer-relay" | "relay" | "idle";

export interface TailscalePeer {
  name: string;
  connection: PeerConnection;
  address: string;
  relay: string;
  active: boolean;
}

export interface TailscaleStatus {
  mode: "system" | "managed" | "unknown";
  installed: boolean;
  version: string;
  installing: boolean;
  install_progress: number;
  running: boolean;
  backend_state: string;
  ipv4: string;
  dns_name: string;
  peers: TailscalePeer[];
  login_url: string;
  login_qr: string;
  error: string;
}

export const getTailscaleStatus = callable<[], TailscaleStatus>("get_tailscale_status");
export const downloadTailscale = callable<[], TailscaleStatus>("download_tailscale");
export const tailscaleLogin = callable<[], ActionResult>("tailscale_login");
export const tailscaleLogout = callable<[], ActionResult>("tailscale_logout");

export interface GuestDevice {
  id: string;
  name: string;
  ips: string[];
  online: boolean;
  connection: PeerConnection | "offline";
}

export interface OpenInvite {
  id: string;
  link: string;
  expires_in: number;
}

export interface DirectStatus {
  public_ip: string;
  ports_open: boolean;
  ready: boolean;
  problem: string;
}

export interface InvitesStatus {
  mode: ConnectionMode;
  direct: DirectStatus | null;
  configured: boolean;
  setup: { active: boolean; url: string; code: string; seconds_left: number };
  invites: OpenInvite[];
  guests: GuestDevice[];
  can_invite: boolean;
  last_event: string;
  error?: string;
}

export const getInvitesStatus = callable<[], InvitesStatus>("get_invites_status");
export const startInviteSetup = callable<[], ActionResult>("start_invite_setup");
export const stopInviteSetup = callable<[], ActionResult>("stop_invite_setup");
export const forgetInviteSetup = callable<[], ActionResult>("forget_invite_setup");
export const createInvite = callable<[], ActionResult>("create_invite");
export const cancelInvite = callable<[inviteId: string], ActionResult>("cancel_invite");
export const removeGuest = callable<[deviceId: string], ActionResult>("remove_guest");
