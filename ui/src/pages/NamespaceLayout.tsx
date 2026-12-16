import { useEffect, useMemo, type ReactNode } from "react";
import {
  ApiError,
  opsApi,
  setHumanUnauthorizedHandler,
  type ChannelOut,
  type NamespaceOut,
  type OpsIdentityOut,
} from "../api/client";
import { EventLog } from "../components/EventLog";
import { ErrorBox } from "../components/ErrorBox";
import { HumanPanel } from "../components/HumanPanel";
import { NamespaceHeader } from "../components/NamespaceLabels";
import { NewRoomButton } from "../components/RoomAdmin";
import { SharedIcon, sharedTitle } from "../components/SharedIcon";
import { ThreadView } from "../components/ThreadView";
import { forgetHuman, useHuman } from "../lib/human";
import { useLive } from "../lib/live";
import { buildLanes, LaneContext, ProviderContext } from "../lib/lanes";
import { displayName, Who } from "../components/Who";
import { href, type NsRoute, type Section } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import { AgentPage } from "./AgentPage";
import { ChannelPage } from "./ChannelPage";
import { AgentsSection, AuditSection, PointersSection } from "./SectionPages";

const SECTIONS: [Section, string][] = [
  ["agents", "Agents"],
  ["pointers", "Read status"],
  ["audit", "Audit"],
];

/** Humans first in "Direct": each opens the page with everything the human wrote or got. */
function HumanLinks({ ns, humans, active }: { ns: string; humans: OpsIdentityOut[]; active?: string }) {
  return (
    <>
      {humans.map((h) => (
        <li key={h.name} className={h.name === active ? "active" : undefined}>
          <a href={href({ page: "agent", ns, name: h.name })} title="all messages of this human">
            <span className="clip">
              <Who name={h.name} role="human" />
            </span>
          </a>
        </li>
      ))}
    </>
  );
}

function ChannelLinks(props: {
  ns: string;
  title: string;
  channels: ChannelOut[];
  active?: string;
  humans?: OpsIdentityOut[];
  activeHuman?: string;
  action?: ReactNode; // an icon button beside the heading, e.g. New room
}) {
  const { ns, title, channels, active, humans = [] } = props;
  return (
    <section>
      <div className="nav-head">
        <h4>{title}</h4>
        {props.action}
      </div>
      <ul className="nav">
        <HumanLinks ns={ns} humans={humans} active={props.activeHuman} />
        {channels.map((c) => (
          <li key={c.id} className={c.id === active ? "active" : undefined}>
            <a href={href({ page: "channel", ns, channelId: c.id })}>
              <span className="clip">{c.kind === "room" ? "#" + c.name : c.name.split("|").map(displayName).join(" ↔ ")}</span>
              {sharedTitle(c) && <SharedIcon title={sharedTitle(c) ?? ""} />}
              <span className="count">{c.last_seq}</span>
            </a>
          </li>
        ))}
        {channels.length === 0 && humans.length === 0 && <li className="muted small">none</li>}
      </ul>
    </section>
  );
}

function Sidebar(props: {
  route: NsRoute;
  info: NamespaceOut | null;
  channels: ChannelOut[];
  agents: OpsIdentityOut[];
  humanPanel: React.ReactNode;
  guest: boolean;
}) {
  const { route, channels, info } = props;
  if (props.guest) return <GuestSidebar {...props} />;
  const active = route.page === "channel" ? route.channelId : undefined;
  const activeHuman = route.page === "agent" ? route.name : undefined;
  const humans = props.agents.filter((a) => a.role === "human" && a.state !== "revoked");
  return (
    <nav className="sidebar">
      <a className="muted small" href={href({ page: "namespaces" })}>
        &larr; namespaces
      </a>
      <div className="ns-name" title={route.ns}>
        {info?.title || info?.handle || route.ns}
        {info?.handle && info.title && <code className="ns-handle-sub">{info.handle}</code>}
      </div>
      <ul className="nav">
        {SECTIONS.map(([section, label]) => (
          <li key={section} className={route.page === "ns" && route.section === section ? "active" : undefined}>
            <a href={href({ page: "ns", ns: route.ns, section })}>{label}</a>
          </li>
        ))}
      </ul>
      <ChannelLinks
        ns={route.ns}
        title="Rooms"
        channels={channels.filter((c) => c.kind === "room")}
        active={active}
        action={<NewRoomButton ns={route.ns} />}
      />
      <ChannelLinks
        ns={route.ns}
        title="Direct"
        channels={channels.filter((c) => c.kind === "direct")}
        active={active}
        humans={humans}
        activeHuman={activeHuman}
      />
      {props.humanPanel}
    </nav>
  );
}

/** A guest sees only the rooms shared with it: no sections, no direct chats. */
function GuestSidebar(props: { route: NsRoute; channels: ChannelOut[]; humanPanel: React.ReactNode }) {
  const { route } = props;
  return (
    <nav className="sidebar guest">
      <a className="muted small" href={href({ page: "namespaces" })}>
        &larr; namespaces
      </a>
      <span className="badge badge-shared">shared with you</span>
      <ul className="nav">
        <li className={route.page === "ns" ? "active" : undefined}>
          <a href={href({ page: "ns", ns: route.ns, section: "agents" })}>About</a>
        </li>
      </ul>
      <ChannelLinks
        ns={route.ns}
        title="Shared rooms"
        channels={props.channels.filter((c) => c.kind === "room")}
        active={route.page === "channel" ? route.channelId : undefined}
      />
      {props.humanPanel}
    </nav>
  );
}

/** The guest's home in a namespace shared with it: read-only labels and its rooms. */
function GuestHome({ info, channels }: { info: NamespaceOut; channels: ChannelOut[] }) {
  return (
    <div className="page">
      <header className="card ns-header shared-header">
        <div className="row wrap">
          <span className="badge badge-shared">shared</span>
          <h2 className="ns-title">
            <code>{info.handle || "-"}</code> {info.title || <span className="muted">(no title)</span>}
          </h2>
        </div>
        {info.description && <div className="muted">{info.description}</div>}
        <div className="small">owner: {info.owner}</div>
      </header>
      <p className="muted">
        {info.owner} shared these rooms with you. You see nothing else of this namespace. Other people's agents read
        these rooms: post nothing private.
      </p>
      <ul className="plain-list">
        {channels
          .filter((c) => c.kind === "room")
          .map((c) => (
            <li key={c.id}>
              <a href={href({ page: "channel", ns: info.id, channelId: c.id })}>#{c.name}</a>{" "}
              <span className="muted small">{c.members.join(", ")}</span>
            </li>
          ))}
      </ul>
    </div>
  );
}

/** The namespace was deleted, or it is no longer shared with you (you left, or your guest agents were revoked). */
function Gone({ ns }: { ns: string }) {
  return (
    <div className="ns-layout no-sidebar">
      <main className="content">
        <div className="page">
          <h2>Namespace not found</h2>
          <p className="muted">
            <code>{ns}</code> does not exist, or you cannot see it any more: it was deleted, or it is no longer shared
            with you.
          </p>
          <a href={href({ page: "namespaces" })}>&larr; namespaces</a>
        </div>
      </main>
    </div>
  );
}

interface LayoutProps {
  route: NsRoute;
  humanName: string;
  onChangeName: () => void;
}

export function NamespaceLayout({ route, humanName, onChangeName }: LayoutProps) {
  const ns = route.ns;
  const version = useLive().versionOf(ns);
  const info = useAsync(() => opsApi.namespace(ns), [ns], version);
  // null while unknown: a guest gets its guest seat, not a human named humanName.
  const guest = info.data ? info.data.shared === true : info.error ? false : null;
  const { human, error: humanError } = useHuman(ns, humanName, guest);
  // A revoked guest seat answers 401: forget its token and ask again whether the namespace is still visible.
  const { reload: reloadInfo } = info;
  useEffect(() => {
    setHumanUnauthorizedHandler((token) => {
      if (token !== human?.token) return;
      forgetHuman(ns);
      reloadInfo();
    });
    return () => setHumanUnauthorizedHandler(() => {});
  }, [ns, human, reloadInfo]);
  const agents = useAsync(() => opsApi.agents(ns), [ns], version);
  const channels = useAsync(() => opsApi.channels(ns), [ns], version);
  const channelList = channels.data ?? [];
  const agentNames = (agents.data ?? []).map((a) => a.name).join("\n");
  const lanes = useMemo(() => buildLanes(agentNames ? agentNames.split("\n") : []), [agentNames]);
  // keyed by a string so the map only changes when a name or a provider does (agent names have no "=")
  const providerKey = (agents.data ?? []).map((a) => `${a.name}=${a.provider}`).join("\n");
  const providers = useMemo(() => {
    const pairs = providerKey ? providerKey.split("\n") : [];
    return new Map(pairs.map((p) => [p.slice(0, p.indexOf("=")), p.slice(p.indexOf("=") + 1)]));
  }, [providerKey]);

  // A chat link becomes the DM channel of the human with the agent once the human is known;
  // replace() keeps the link out of the back history.
  const chatTo = route.page === "chat" ? route.name.trim().toLowerCase() : null;  // the hub lowercases names
  useEffect(() => {
    if (chatTo && human && guest === false) {
      const channelId = "dm:" + [human.name, chatTo].sort().join("|");
      window.location.replace(href({ page: "channel", ns, channelId }));
    }
  }, [chatTo, human, ns, guest]);

  const content = () => {
    if (route.page === "chat" && guest !== true) {
      return <p className="muted">opening the chat with {route.name}…</p>;
    }
    if (route.page === "channel") {
      return (
        <ChannelPage
          key={route.channelId}
          ns={ns}
          channelId={route.channelId}
          channel={channelList.find((c) => c.id === route.channelId)}
          agents={agents.data ?? []}
          human={human}
          version={version}
          owner={guest === false}
        />
      );
    }
    if (guest === null) return <p className="muted">loading…</p>;
    if (guest) {
      if (route.page === "thread") return <ThreadView ns={ns} threadId={route.threadId} version={version} human={human} />;
      return info.data ? <GuestHome info={info.data} channels={channelList} /> : null;
    }
    if (route.page === "agent") {
      return (
        <AgentPage
          key={route.name}
          ns={ns}
          name={route.name}
          agents={agents.data ?? []}
          channels={channelList}
          human={human}
          version={version}
        />
      );
    }
    if (route.page === "thread") {
      return <ThreadView ns={ns} threadId={route.threadId} version={version} human={human} />;
    }
    if (route.page === "chat") return null;
    switch (route.section) {
      case "agents":
        return <AgentsSection ns={ns} agents={agents.data} error={agents.error} channels={channels.data} />;
      case "pointers":
        return <PointersSection ns={ns} version={version} channels={channels.data} />;
      case "audit":
        return <AuditSection ns={ns} version={version} />;
    }
  };

  if (info.error instanceof ApiError && info.error.code === "not_found") {
    forgetHuman(ns);
    return <Gone ns={ns} />;
  }

  return (
    <LaneContext.Provider value={lanes}>
    <ProviderContext.Provider value={providers}>
    <div className="ns-layout">
      <Sidebar
        route={route}
        info={info.data ?? null}
        channels={channelList}
        agents={agents.data ?? []}
        humanPanel={
          <HumanPanel
            name={guest ? (human?.name ?? "your guest seat") : humanName}
            human={human}
            error={humanError}
            onChangeName={guest ? undefined : onChangeName}
          />
        }
        guest={guest === true}
      />
      <main className="content">
        {route.page === "ns" && guest === false && <NamespaceHeader ns={ns} version={version} />}
        <ErrorBox error={channels.error} />
        {content()}
      </main>
      <EventLog ns={ns} />
    </div>
    </ProviderContext.Provider>
    </LaneContext.Provider>
  );
}
