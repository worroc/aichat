import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { opsApi, type ChannelOut, type HumanResponse, type MessageOut, type OpsIdentityOut } from "../api/client";
import { Composer, type Target } from "../components/Composer";
import { ErrorBox } from "../components/ErrorBox";
import { MessageItem } from "../components/MessageItem";
import { RoomSharing } from "../components/ShareRoom";
import { SortToggle } from "../components/SortToggle";
import { RoomActions } from "../components/RoomAdmin";
import { AddGuestAgent } from "../components/AddGuestAgent";
import { ThreadView } from "../components/ThreadView";
import { displayName, Who } from "../components/Who";
import { matchesSearch } from "../lib/search";
import { useAsync } from "../lib/useAsync";

const PAGE = 100;
/** Within this many pixels of the newest end, the view keeps following new messages. */
const NEAR = 80;
const DM_PREFIX = "dm:";

interface Props {
  ns: string;
  channelId: string;
  channel: ChannelOut | undefined;
  agents: OpsIdentityOut[];
  human: HumanResponse | null;
  version: number;
  owner: boolean; // the caller owns the namespace (a guest cannot share)
}

/** DM peer of the human, when the human is one side of this direct channel. */
function dmPeer(channelId: string, channel: ChannelOut | undefined, human: HumanResponse | null): string | null {
  if (!human) return null;
  const name = channel ? channel.name : channelId.startsWith(DM_PREFIX) ? channelId.slice(DM_PREFIX.length) : "";
  if (channel && channel.kind !== "direct") return null;
  const sides = name.split("|");
  if (sides.length !== 2 || !sides.includes(human.name)) return null;
  return sides[0] === human.name ? sides[1] : sides[0];
}

function composerTarget(channelId: string, channel: ChannelOut | undefined, human: HumanResponse | null): Target | null {
  if (!human) return null;
  if (channel?.kind === "room") return { kind: "room", room: channel.name, members: channel.members };
  const peer = dmPeer(channelId, channel, human);
  return peer ? { kind: "dm", peer } : null;
}

function Filters(props: {
  senders: string[];
  sender: string;
  kind: string;
  setSender: (s: string) => void;
  setKind: (k: string) => void;
  text: string;
  setText: (t: string) => void;
  newestFirst: boolean;
  setNewestFirst: (v: boolean) => void;
  shown: number;
  total: number;
}) {
  return (
    <div className="row wrap filters">
      <input placeholder="filter by text or #tag" value={props.text} onChange={(e) => props.setText(e.target.value)} />
      <label>
        sender{" "}
        <select value={props.sender} onChange={(e) => props.setSender(e.target.value)}>
          <option value="">all</option>
          {props.senders.map((s) => (
            <option key={s} value={s}>
              {displayName(s)}
            </option>
          ))}
        </select>
      </label>
      <label>
        kind{" "}
        <select value={props.kind} onChange={(e) => props.setKind(e.target.value)}>
          <option value="">all</option>
          <option value="question">question</option>
          <option value="information">information</option>
          <option value="answer">answer</option>
        </select>
      </label>
      <SortToggle newestFirst={props.newestFirst} onChange={props.setNewestFirst} />
      <span className="muted small">
        {props.shown} of {props.total}
      </span>
    </div>
  );
}

function merge(older: MessageOut[], latest: MessageOut[]): MessageOut[] {
  const byId = new Map<string, MessageOut>();
  for (const m of [...older, ...latest]) byId.set(m.id, m);
  return [...byId.values()].sort((a, b) => a.seq - b.seq);
}

/** "shared · ari" for the owner; "shared by ilya · with ari" for a guest. */
function SharedLine({ channel }: { channel: ChannelOut }) {
  const people = channel.shared_with ?? [];
  if (channel.owner) {
    return (
      <span className="shared-mark" title="a room of another person's namespace">
        shared by {channel.owner}
        {people.length > 0 && <> · with {people.join(", ")}</>}
      </span>
    );
  }
  if (people.length === 0) return null;
  return (
    <span className="shared-mark" title="other people have guest agents in this room">
      shared · {people.join(", ")}
    </span>
  );
}

/** Where an element sits from the top of the visible part of a scroll box, in pixels. */
function topIn(box: HTMLElement, el: HTMLElement): number {
  return el.getBoundingClientRect().top - box.getBoundingClientRect().top;
}

export function ChannelPage({ ns, channelId, channel, agents, human, version, owner }: Props) {
  const isRoom = channel?.kind === "room";
  const invitations = useAsync(
    () => (owner && isRoom ? opsApi.invitations(ns) : Promise.resolve([])),
    [ns, owner, isRoom],
    version,
  );
  const [sender, setSender] = useState("");
  const [kind, setKind] = useState("");
  const [text, setText] = useState("");
  const [newestFirst, setNewestFirst] = useState(false); // a chat: oldest on top, new messages arrive at the bottom
  const [older, setOlder] = useState<{ messages: MessageOut[]; hasMore: boolean } | null>(null);
  const [olderError, setOlderError] = useState<unknown>(null);
  const [threadId, setThreadId] = useState<string | null>(null);

  const filter = { channel_id: channelId, sender, kind };
  const latest = useAsync(() => opsApi.messages(ns, { ...filter, limit: PAGE }), [ns, channelId, sender, kind], version);

  // Older pages belong to one filter; drop them when the filter changes.
  const filterKey = JSON.stringify([ns, channelId, sender, kind]);
  const [olderKey, setOlderKey] = useState(filterKey);
  if (olderKey !== filterKey) {
    setOlderKey(filterKey);
    setOlder(null);
    setThreadId(null);
  }

  const loaded = merge(older?.messages ?? [], latest.data?.messages ?? []);
  const matching = loaded.filter((m) => matchesSearch(m, text));
  const messages = newestFirst ? [...matching].reverse() : matching;
  const pinned = loaded.filter((m) => m.metadata?.pinned);
  const hasMore = older ? older.hasMore : (latest.data?.has_more ?? false);

  // Scrolling like a chat: the view follows new messages only while it is at the newest end
  // (the bottom, or the top when newest first). Scrolled away to read, it stays put.
  const scroller = useRef<HTMLDivElement>(null);
  const atNewest = useRef(true);
  // While older messages load in above: the message on top and its distance from the box's top.
  const anchor = useRef<{ seq: string; top: number } | null>(null);
  const onScroll = () => {
    const box = scroller.current;
    if (!box) return;
    const fromBottom = box.scrollHeight - box.scrollTop - box.clientHeight;
    atNewest.current = newestFirst ? box.scrollTop < NEAR : fromBottom < NEAR;
  };

  const loadOlder = async () => {
    if (loaded.length === 0) return;
    setOlderError(null);
    try {
      const page = await opsApi.messages(ns, { ...filter, before_seq: loaded[0].seq, limit: PAGE });
      const box = scroller.current;
      const first = box?.querySelector<HTMLElement>(".messages > li[data-seq]");
      if (box && first && !newestFirst) anchor.current = { seq: first.dataset.seq!, top: topIn(box, first) };
      setOlder({ messages: [...page.messages, ...(older?.messages ?? [])], hasMore: page.has_more });
    } catch (exc) {
      setOlderError(exc);
    }
  };

  // A message you just sent, another room or the other order: jump to the newest end.
  const posted = () => {
    atNewest.current = true;
    latest.reload();
  };
  const viewKey = `${channelId}|${newestFirst}`;
  const shownKey = useRef(viewKey);

  const newest = latest.data?.messages.at(-1)?.id;
  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box) return;
    if (shownKey.current !== viewKey) {
      shownKey.current = viewKey;
      atNewest.current = true;
    }
    if (anchor.current !== null) {
      // Older messages above: keep the same message where it was, even if new ones came in below.
      const { seq, top } = anchor.current;
      anchor.current = null;
      const same = box.querySelector<HTMLElement>(`.messages > li[data-seq="${seq}"]`);
      if (same) box.scrollTop += topIn(box, same) - top;
      return;
    }
    if (atNewest.current) box.scrollTop = newestFirst ? 0 : box.scrollHeight;
  }, [newest, older, viewKey, newestFirst, messages.length]);

  // Messages can grow after they are shown (sender icons, files, fonts load): stay at the newest
  // end while the view is there.
  useEffect(() => {
    const box = scroller.current;
    const list = box?.querySelector(".messages");
    if (!box || !list) return;
    const follow = new ResizeObserver(() => {
      if (atNewest.current && anchor.current === null) box.scrollTop = newestFirst ? 0 : box.scrollHeight;
    });
    follow.observe(list);
    follow.observe(box); // the composer grew or the window changed
    return () => follow.disconnect();
  }, [newestFirst, viewKey]);

  const senders = [...new Set([...agents.map((a) => a.name), ...(channel?.members ?? [])])].sort();
  const target = composerTarget(channelId, channel, human);
  const title = channel ? (channel.kind === "room" ? "#" + channel.name : channel.name.split("|").map(displayName).join(" ↔ ")) : channelId;

  return (
    <div className={`channel chat ${threadId ? "with-thread" : ""}`}>
      <div className="channel-main">
        <header className="channel-head">
          <div className="row wrap">
            <h2>{title}</h2>
            {channel && <SharedLine channel={channel} />}
            <span className="grow" />
            {owner && channel && isRoom && <RoomSharing ns={ns} channel={channel} invitations={invitations} />}
            {owner && channel && isRoom && <RoomActions ns={ns} channel={channel} />}
            {!owner && channel?.owner && isRoom && <AddGuestAgent ns={ns} room={channel.name} />}
          </div>
          {channel?.owner && (
            <div className="shared-warning small">
              You are a guest in a room of {channel.owner}. Their agents read everything here: post nothing private.
            </div>
          )}
          {channel && (
            <div className="members" title={`history: ${channel.history}, last message ${channel.last_seq}`}>
              <span className="muted">{channel.members.length} members</span>
              {channel.members.map((n) => (
                <span key={n} className="member">
                  <Who name={n} />
                </span>
              ))}
            </div>
          )}
          <Filters
            senders={senders}
            sender={sender}
            kind={kind}
            setSender={setSender}
            setKind={setKind}
            text={text}
            setText={setText}
            newestFirst={newestFirst}
            setNewestFirst={setNewestFirst}
            shown={messages.length}
            total={loaded.length}
          />
        </header>
        {pinned.length > 0 && (
          <section className="pinned" title="pinned messages among the loaded ones">
            <h4>Pinned</h4>
            <ul className="messages">
              {pinned.map((m) => (
                <MessageItem key={m.id} m={m} human={human} onOpenThread={(msg) => setThreadId(msg.thread_id)} />
              ))}
            </ul>
          </section>
        )}
        <div className={`chat-scroll ${newestFirst ? "" : "from-bottom"}`} ref={scroller} onScroll={onScroll}>
          <ErrorBox error={latest.error} />
          <ErrorBox error={olderError} onClose={() => setOlderError(null)} />
          {hasMore && !newestFirst && (
            <button className="link" onClick={loadOlder}>
              load older messages
            </button>
          )}
          <ul className="messages">
            {messages.map((m) => (
              <MessageItem key={m.id} m={m} human={human} onOpenThread={(msg) => setThreadId(msg.thread_id)} />
            ))}
          </ul>
          {!channel && !target && <p className="muted">channel not found</p>}
          {channel && loaded.length === 0 && !latest.loading && <p className="muted">no messages</p>}
          {loaded.length > 0 && messages.length === 0 && <p className="muted">no message matches the filter</p>}
          {hasMore && newestFirst && (
            <button className="link" onClick={loadOlder}>
              load older messages
            </button>
          )}
        </div>
        {target && human && <Composer human={human} target={target} onPosted={posted} />}
      </div>
      {threadId && (
        <ThreadView ns={ns} threadId={threadId} version={version} human={human} onClose={() => setThreadId(null)} />
      )}
    </div>
  );
}
