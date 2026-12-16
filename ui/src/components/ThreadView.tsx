import { opsApi, type HumanResponse } from "../api/client";
import { useAsync } from "../lib/useAsync";
import { ErrorBox } from "./ErrorBox";
import { IconButton } from "./Icon";
import { MessageItem } from "./MessageItem";

interface Props {
  ns: string;
  threadId: string;
  version: number;
  human: HumanResponse | null;
  onClose?: () => void;
}

/** All messages of one thread (a question and its answers, or a reply chain). */
export function ThreadView({ ns, threadId, version, human, onClose }: Props) {
  const { data, error, reload } = useAsync(() => opsApi.messages(ns, { thread_id: threadId, limit: 200 }), [ns, threadId], version);
  return (
    <div className="thread">
      <header className="row">
        <h3>Thread</h3>
        <code className="muted small">{threadId}</code>
        <span className="grow" />
        <IconButton icon="refresh" label="Refresh the thread" tone="accent" onClick={reload} />
        {onClose && <IconButton icon="close" label="Close the thread" onClick={onClose} />}
      </header>
      <ErrorBox error={error} />
      <ul className="messages">
        {(data?.messages ?? []).map((m) => (
          <MessageItem key={m.id} m={m} human={human} showChannel />
        ))}
      </ul>
      {data && data.messages.length === 0 && <p className="muted">empty thread</p>}
    </div>
  );
}
