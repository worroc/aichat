// Tiny hash router. Hash URLs keep reloads away from the dev proxy,
// which forwards paths like /rooms and /dm to the API server.
import { useEffect, useState } from "react";

export type Section = "agents" | "pointers" | "audit";

export type Route =
  | { page: "namespaces" }
  | { page: "people" }
  | { page: "invitations" }
  | { page: "keys" }
  | { page: "shared" }
  | { page: "audit" }
  | { page: "attachments" }
  | { page: "ns"; ns: string; section: Section }
  | { page: "channel"; ns: string; channelId: string }
  | { page: "thread"; ns: string; threadId: string }
  | { page: "agent"; ns: string; name: string }
  // Direct chat link: opens the DM of the UI's human with this agent (made for links from sessions).
  | { page: "chat"; ns: string; name: string };

const SECTIONS: Section[] = ["agents", "pointers", "audit"]; // an old #/ns/X/questions link opens agents

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  if (parts[0] === "people" || parts[0] === "invitations" || parts[0] === "keys" || parts[0] === "shared" || parts[0] === "audit" || parts[0] === "attachments") return { page: parts[0] };
  if (parts[0] !== "ns" || !parts[1]) return { page: "namespaces" };
  const ns = parts[1];
  if (parts[2] === "c" && parts[3]) return { page: "channel", ns, channelId: parts[3] };
  if (parts[2] === "t" && parts[3]) return { page: "thread", ns, threadId: parts[3] };
  if (parts[2] === "a" && parts[3]) return { page: "agent", ns, name: parts[3] };
  if (parts[2] === "chat" && parts[3]) return { page: "chat", ns, name: parts[3] };
  const section = SECTIONS.find((s) => s === parts[2]) ?? "agents";
  return { page: "ns", ns, section };
}

export function href(route: Route): string {
  const e = encodeURIComponent;
  switch (route.page) {
    case "namespaces":
      return "#/";
    case "people":
    case "invitations":
    case "keys":
    case "shared":
    case "audit":
    case "attachments":
      return `#/${route.page}`;
    case "ns":
      return `#/ns/${e(route.ns)}/${route.section}`;
    case "channel":
      return `#/ns/${e(route.ns)}/c/${e(route.channelId)}`;
    case "thread":
      return `#/ns/${e(route.ns)}/t/${e(route.threadId)}`;
    case "agent":
      return `#/ns/${e(route.ns)}/a/${e(route.name)}`;
    case "chat":
      return `#/ns/${e(route.ns)}/chat/${e(route.name)}`;
  }
}

/** The routes inside one namespace. */
export type NsRoute = Extract<Route, { ns: string }>;

export function navigate(route: Route): void {
  window.location.hash = href(route);
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
