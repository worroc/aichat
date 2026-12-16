import { useCallback, useEffect, useState } from "react";
import { getOperatorKey, opsApi, setOperatorKey, setUnauthorizedHandler, type OperatorWhoAmI } from "./api/client";
import { ErrorBox } from "./components/ErrorBox";
import { EventLog } from "./components/EventLog";
import { Toasts } from "./components/Toasts";
import { LiveProvider, useLive } from "./lib/live";
import { clearHumanTokens, getHumanName, setHumanName } from "./lib/human";
import { isOpen, useMyInvitations } from "./lib/invitations";
import { href, useRoute, type Route } from "./lib/router";
import { InvitationsPage } from "./pages/InvitationsPage";
import { SharedRoomsPage } from "./pages/SharedRoomsPage";
import { AttachmentsPage } from "./pages/AttachmentsPage";
import { AuditPage } from "./pages/AuditPage";
import { KeysPage } from "./pages/KeysPage";
import { Login } from "./pages/Login";
import { NamespaceLayout } from "./pages/NamespaceLayout";
import { NamespacesPage } from "./pages/NamespacesPage";
import { PeoplePage } from "./pages/PeoplePage";

/** The main key manages people only: no namespaces, no live stream. */
function MainKeyApp({ me, onLogout }: { me: OperatorWhoAmI; onLogout: () => void }) {
  const route = useRoute();
  const people: Route = { page: "people" };
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">aichat operator</span>
        <TopLink route={people} current={route.page === "audit" ? route : people}>
          People
        </TopLink>
        <TopLink route={{ page: "audit" }} current={route}>
          Audit
        </TopLink>
        <span className="grow" />
        <span className="muted">main key</span>
        <button className="link" onClick={onLogout}>
          sign out
        </button>
      </header>
      <div className="ns-layout no-sidebar">
        <main className="content">{route.page === "audit" ? <AuditPage hub /> : <PeoplePage me={me} />}</main>
      </div>
    </div>
  );
}

function TopLink({ route, current, children }: { route: Route; current: Route; children: React.ReactNode }) {
  const active = route.page === current.page;
  return (
    <a href={href(route)} className={active ? "topbar-link active" : "topbar-link"}>
      {children}
    </a>
  );
}

function PersonApp(props: {
  me: OperatorWhoAmI;
  person: string;
  humanName: string;
  onChangeName: () => void;
  onLogout: () => void;
  onOwnKey: (key: string, keyName: string) => void;
}) {
  const route = useRoute();
  const { globalVersion } = useLive();
  const invitations = useMyInvitations(globalVersion);
  const open = (invitations.data ?? []).filter((i) => isOpen(i)).length;
  const page = () => {
    switch (route.page) {
      case "namespaces":
        return <NamespacesPage />;
      case "people":
        return <PeoplePage me={props.me} onOwnKey={props.onOwnKey} />;
      case "invitations":
        return <InvitationsPage invitations={invitations} />;
      case "keys":
        return <KeysPage />;
      case "shared":
        return <SharedRoomsPage />;
      case "audit":
        return <AuditPage peopleLog={!!props.me.audit} />;
      case "attachments":
        return <AttachmentsPage version={globalVersion} />;
      default:
        return null;
    }
  };
  const inNamespace = "ns" in route;
  return (
    <div className="app">
      <header className="topbar">
        <a href="#/" className="brand">
          aichat
        </a>
        <TopLink route={{ page: "namespaces" }} current={route}>
          Namespaces
        </TopLink>
        <TopLink route={{ page: "shared" }} current={route}>
          Shared rooms
        </TopLink>
        <TopLink route={{ page: "invitations" }} current={route}>
          Invitations
          {open > 0 && (
            <span className="count-badge" title={`${open} open invitation${open === 1 ? "" : "s"}`}>
              {open}
            </span>
          )}
        </TopLink>
        <TopLink route={{ page: "attachments" }} current={route}>
          Attachments
        </TopLink>
        <TopLink route={{ page: "people" }} current={route}>
          People
        </TopLink>
        <TopLink route={{ page: "audit" }} current={route}>
          Audit
        </TopLink>
        <TopLink route={{ page: "keys" }} current={route}>
          My keys
        </TopLink>
        <span className="grow" />
        <strong title="you are signed in as this person">{props.person}</strong>
        <button className="link" onClick={props.onLogout}>
          sign out
        </button>
      </header>
      <Toasts />
      {inNamespace ? (
        <NamespaceLayout route={route} humanName={props.humanName} onChangeName={props.onChangeName} />
      ) : (
        <div className="ns-layout no-sidebar">
          <main className="content">{page()}</main>
          <EventLog />
        </div>
      )}
    </div>
  );
}

export function App() {
  const [key, setKey] = useState<string | null>(() => getOperatorKey());
  const [name, setName] = useState<string | null>(() => getHumanName());
  const [me, setMe] = useState<OperatorWhoAmI | null>(null);
  const [meError, setMeError] = useState<unknown>(null);

  const logout = useCallback(() => {
    clearHumanTokens(); // the next person in this tab must not post with these
    setOperatorKey(null);
    setKey(null);
    setMe(null);
  }, []);

  useEffect(() => setUnauthorizedHandler(logout), [logout]);

  // A key kept from an earlier visit did not pass the login page: ask whose it is.
  useEffect(() => {
    if (!key || me) return;
    let live = true;
    setMeError(null);
    opsApi.whoami().then(
      (value) => live && setMe(value),
      (exc: unknown) => live && setMeError(exc),
    );
    return () => {
      live = false;
    };
  }, [key, me]);

  const login = (value: string, humanName: string, who: OperatorWhoAmI) => {
    clearHumanTokens();
    setOperatorKey(value);
    setKey(value);
    setMe(who);
    if (!who.main) {
      setHumanName(humanName);
      setName(humanName);
    }
  };

  // An admin reset its own keys: the old key no longer works, so this tab moves to the new one.
  const rekey = useCallback((value: string, keyName: string) => {
    setOperatorKey(value);
    setKey(value);
    setMe((m) => m && { ...m, key: keyName });
  }, []);

  // Clears only the in-memory name: the login page shows the saved one to edit.
  const changeName = useCallback(() => setName(null), []);

  if (key && !me) {
    return (
      <div className="login">
        <div className="card">
          {meError ? <ErrorBox error={meError} /> : <p className="muted">checking the key…</p>}
          <button className="link" onClick={logout}>
            sign out
          </button>
        </div>
      </div>
    );
  }
  if (key && me?.main) return <MainKeyApp me={me} onLogout={logout} />;
  if (!key || !me || !name) return <Login initialKey={key} initialName={getHumanName()} onLogin={login} />;

  return (
    <LiveProvider operatorKey={key} onUnauthorized={logout}>
      <PersonApp
        me={me}
        person={me.person ?? me.operator}
        humanName={name}
        onChangeName={changeName}
        onLogout={logout}
        onOwnKey={rekey}
      />
    </LiveProvider>
  );
}
