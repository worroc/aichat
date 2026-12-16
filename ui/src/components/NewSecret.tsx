import { CopyButton } from "./CopyButton";

/** A key shown once: the hub keeps only its hash. */
export function NewSecret({ title, secret, onClose }: { title: React.ReactNode; secret: string; onClose: () => void }) {
  return (
    <div className="card highlight">
      <p>
        {title} Copy it now and keep it private. <strong>It cannot be shown again.</strong> Put it in{" "}
        <code>~/.config/aichat/operator_key</code> or <code>$AICHAT_OPERATOR_KEY</code>, or sign in to this UI with it.
      </p>
      <div className="row">
        <code className="secret">{secret}</code>
        <CopyButton text={secret} label="Copy the key" />
        <button className="link" onClick={onClose}>
          done
        </button>
      </div>
    </div>
  );
}
