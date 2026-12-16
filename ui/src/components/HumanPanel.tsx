import type { HumanResponse } from "../api/client";
import { ErrorBox } from "./ErrorBox";
import { IconButton } from "./Icon";
import { Who } from "./Who";

interface Props {
  name: string;
  human: HumanResponse | null;
  error: unknown;
  onChangeName?: () => void; // left out for a guest: the hub picks the name of its seat
}

/** Who the UI posts as in this namespace (the name from the login page). */
export function HumanPanel({ name, human, error, onChangeName }: Props) {
  return (
    <section className="human-panel">
      <h4>You</h4>
      <div className="row">
        <strong className="clip" title={name}>
          <Who name={name} role="human" />
        </strong>
        <span className="grow" />
        {onChangeName && <IconButton icon="edit" label="Change the name you post as" tone="accent" onClick={onChangeName} />}
      </div>
      {!human && !error && <span className="muted small">joining...</span>}
      <ErrorBox error={error} />
    </section>
  );
}
