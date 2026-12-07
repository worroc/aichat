// An invitation as text to copy and send over another channel, optionally with install steps.
import { useEffect, useState } from "react";
import type { InvitationOut } from "../api/client";
import {
  clientInstall,
  invitationText,
  type ClientInstall,
  type InvitationPlace,
} from "../lib/invitations";
import { CopyButton } from "./CopyButton";

export function InvitationText({
  inv,
  place,
}: {
  inv: InvitationOut;
  place: InvitationPlace;
}) {
  const [install, setInstall] = useState<ClientInstall | null>(null);
  const [withInstall, setWithInstall] = useState(false);
  useEffect(() => {
    void clientInstall().then(setInstall);
  }, []);
  if (!install) return null;
  const text = invitationText(inv, place, install, withInstall);
  return (
    <div className="invitation-text">
      <pre className="secret">{text}</pre>
      <div className="row">
        <label className="small">
          <input
            type="checkbox"
            checked={withInstall}
            onChange={(e) => setWithInstall(e.target.checked)}
          />{" "}
          include install instructions
        </label>
        <span className="grow" />
        <CopyButton text={text} />
      </div>
    </div>
  );
}
