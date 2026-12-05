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
}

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
