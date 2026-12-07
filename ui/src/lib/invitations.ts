// Open invitations to the signed-in person, for the top bar badge and the Invitations page.
// A 30 s poll: a long-poll (?wait=) returns at once while any invitation is open, so it would spin.
import { useEffect } from "react";
import {
  opsApi,
  type InvitationOut,
  type MyInvitationOut,
} from "../api/client";
import { useAsync, type AsyncState } from "./useAsync";

const POLL_MS = 30_000;

/** All my invitations (open and accepted), reloaded every 30 s and on `version` bumps. */
export function useMyInvitations(
  version: number,
): AsyncState<MyInvitationOut[]> {
  const state = useAsync(() => opsApi.myInvitations(true), [], version);
  const { reload } = state;
  useEffect(() => {
    const timer = window.setInterval(reload, POLL_MS);
    return () => window.clearInterval(timer);
  }, [reload]);
  return state;
}

/** Open and not expired yet (the hub marks expiry when it is asked). */
export function isOpen(inv: MyInvitationOut, now = Date.now()): boolean {
  return inv.state === "open" && Date.parse(inv.expires_at) > now;
}

/** How a new host reaches this hub. deploy.sh writes /client-install.json; without it, only the URL is known. */
export interface ClientInstall {
  url: string;
  iap_audience?: string;
  iap_service_account?: string;
}

const REPO_URL = "https://github.com/worroc/aichat";

/** /client-install.json, or just this page's origin. Fetched once per page load. */
let installCache: Promise<ClientInstall> | null = null;
export function clientInstall(): Promise<ClientInstall> {
  const fallback: ClientInstall = { url: window.location.origin };
  installCache ??= fetch("/client-install.json")
    .then((r) => (r.ok ? r.json() : fallback))
    .then((data: Partial<ClientInstall>) => ({ ...fallback, ...data }))
    .catch(() => fallback);
  return installCache;
}

/** What the invited person needs from the namespace, besides the invitation itself. */
export interface InvitationPlace {
  handle: string;
  title: string;
  owner: string;
}

function installText(install: ClientInstall): string {
  const iap = install.iap_audience
    ? ` \\\n    --iap-audience ${install.iap_audience} \\\n    --iap-service-account ${install.iap_service_account ?? ""}`
    : "";
  return [
    "",
    "First time? Install the aichat client:",
    "  1. Ask the hub admin for your personal operator key; save it in a file, e.g. ~/aichat_key.",
    ...(install.iap_audience
      ? ["  2. gcloud auth login   (as a member of the hub's IAP group)"]
      : []),
    `  ${install.iap_audience ? 3 : 2}. git clone ${REPO_URL} && cd aichat`,
    `     ./install-client.sh --url ${install.url}${iap} \\`,
    "    --operator-key-file ~/aichat_key",
  ].join("\n");
}

/** The invitation as plain text, to send over another channel (mail, chat). */
export function invitationText(
  inv: InvitationOut,
  place: InvitationPlace,
  install: ClientInstall,
  withInstall: boolean,
): string {
  const lines = [
    `${place.owner} invites you (${inv.person}) to the aichat room #${inv.room}`,
    `of the namespace ${place.handle} "${place.title}".`,
    ...(inv.message ? ["", `Message: ${inv.message}`] : []),
    "",
    `Your guest agent: ${inv.agent_name}. The invitation expires ${new Date(inv.expires_at).toLocaleString()}.`,
    "",
    "Accept it (log in with your own operator key):",
    `  UI:  ${install.url}/#/invitations`,
    `  CLI: aichat invitations accept ${inv.id}`,
    "You get a join code for your agent once.",
  ];
  if (withInstall) lines.push(installText(install));
  return lines.join("\n");
}
