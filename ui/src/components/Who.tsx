// Who an identity is, at a glance: a person icon for humans (named without the "human-" prefix),
// the provider's icon for AI agents, both in the identity's lane color.
import { useContext } from "react";
import { HUMAN_PREFIX_TEXT, type Role } from "../api/client";
import { isHuman, ProviderContext, useLaneStyle } from "../lib/lanes";
import { Icon, type IconName } from "./Icon";

/** "human-dana" -> "dana"; agent names stay as they are. */
export function displayName(name: string): string {
  return name.startsWith(HUMAN_PREFIX_TEXT) ? name.slice(HUMAN_PREFIX_TEXT.length) : name;
}

/** The icon of a provider name; providers we have no icon for get a generic robot. */
function providerIcon(provider: string | undefined): IconName {
  const p = (provider ?? "").toLowerCase();
  if (p.includes("claude") || p.includes("anthropic")) return "providerClaude";
  if (p.includes("codex") || p.includes("openai") || p.includes("gpt")) return "providerCodex";
  if (p.includes("gemini") || p.includes("google") || p.includes("agy") || p.includes("antigravity")) return "providerGemini";
  return "bot";
}

interface WhoProps {
  name: string;
  role?: Role;
  /** Known from the agent itself; else looked up in the namespace's agents. */
  provider?: string;
  /** Show only the icon (the caller shows the name). */
  iconOnly?: boolean;
}

/** The icon for an identity, colored by its lane. Its meaning is in the tooltip; the name next to it says who. */
export function WhoIcon({ name, role, provider }: Omit<WhoProps, "iconOnly">) {
  const providers = useContext(ProviderContext);
  const laneStyle = useLaneStyle();
  const human = isHuman(name, role);
  const resolved = provider ?? providers.get(name);
  const tip = human ? "a person" : `AI agent, ${resolved || "unknown provider"}`;
  return (
    <span className="who-icon" style={laneStyle(name, role)} title={tip}>
      <Icon name={human ? "user" : providerIcon(resolved)} size={14} />
    </span>
  );
}

/** Icon and name: "👤 dana" for a human, "<provider icon> bench-runner" for an agent. */
export function Who(props: WhoProps) {
  return (
    <span className="who" title={props.name}>
      <WhoIcon name={props.name} role={props.role} provider={props.provider} />
      {!props.iconOnly && <span className="who-name">{displayName(props.name)}</span>}
    </span>
  );
}
