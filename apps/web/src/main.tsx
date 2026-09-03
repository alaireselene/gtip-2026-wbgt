import { type FormEvent, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, InlineLoading, InlineNotification, TextInput, Theme, Tile } from "@carbon/react";
import "@carbon/styles/css/styles.css";

import {
  ApiError,
  getDevices,
  getDelivery,
  getEvents,
  getHeatScreening,
  getMonitoring,
  getPublicSettings,
  getSupervisor,
  login,
  logout,
  openEventStream,
} from "./api";
import "./dashboard.css";
import { type DashboardData, SupervisorDashboard } from "./supervisor-dashboard";

type Screen =
  | { kind: "checking" }
  | { kind: "signed-out" }
  | { kind: "ready"; data: DashboardData; refreshError: boolean }
  | { kind: "error"; message: string };

async function loadDashboard(): Promise<DashboardData> {
  const [supervisor, monitoring, events, devices, settings, delivery, heat] = await Promise.all([
    getSupervisor(),
    getMonitoring(),
    getEvents(),
    getDevices(),
    getPublicSettings(),
    getDelivery(),
    getHeatScreening(),
  ]);
  return { supervisor, monitoring, events, devices, settings, delivery, heat };
}

function Login({ onLogin }: { readonly onLogin: (username: string, password: string) => Promise<void> }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      await onLogin(username, password);
    } catch {
      setError("Login failed. Check your supervisor username and password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-shell">
      <Tile className="login-panel">
        <p className="eyebrow">LOCAL SAFETY MONITORING</p>
        <h1>WBGT Field Pilot</h1>
        <p>Sign in to review local monitoring and alerts.</p>
        <form onSubmit={submit}>
          <TextInput id="username" labelText="Supervisor username" autoComplete="username" value={username} onChange={(event) => setUsername(event.currentTarget.value)} />
          <TextInput id="password" labelText="Password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.currentTarget.value)} />
          {error ? <InlineNotification kind="error" title="Sign-in failed" subtitle={error} lowContrast hideCloseButton /> : null}
          <Button type="submit" disabled={submitting}>{submitting ? "Signing in…" : "Sign in"}</Button>
        </form>
      </Tile>
    </main>
  );
}

function App() {
  const [screen, setScreen] = useState<Screen>({ kind: "checking" });
  const dataRevision = useRef(0);

  useEffect(() => {
    void loadDashboard()
      .then((data) => setScreen({ kind: "ready", data, refreshError: false }))
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) {
          setScreen({ kind: "signed-out" });
          return;
        }
        setScreen({ kind: "error", message: "Cannot reach the local API." });
      });
  }, []);

  useEffect(() => {
    if (screen.kind !== "ready") return;
    let cancelled = false;
    let timeout: number | undefined;
    const refresh = () => {
      const requestedAtRevision = dataRevision.current;
      void Promise.all([getMonitoring(), getEvents(), getDevices(), getDelivery(), getHeatScreening()])
        .then(([monitoring, events, devices, delivery, heat]) => {
          if (cancelled || requestedAtRevision !== dataRevision.current) return;
          setScreen((current) => current.kind === "ready"
            ? { kind: "ready", data: { ...current.data, monitoring, events, devices, delivery, heat }, refreshError: false }
            : current);
        })
        .catch((error: unknown) => {
          if (error instanceof ApiError && error.status === 401) {
            setScreen({ kind: "signed-out" });
            return;
          }
          setScreen((current) => current.kind === "ready" ? { ...current, refreshError: true } : current);
        })
        .finally(() => {
          if (!cancelled) timeout = window.setTimeout(refresh, 5_000);
        });
    };
    timeout = window.setTimeout(refresh, 5_000);
    return () => {
      cancelled = true;
      if (timeout !== undefined) window.clearTimeout(timeout);
    };
  }, [screen.kind]);

  useEffect(() => {
    if (screen.kind !== "ready") return;
    return openEventStream(
      (event) => setScreen((current) => {
        if (current.kind !== "ready") return current;
        const exists = current.data.events.some((item) => item.event_id === event.event_id);
        const events = exists
          ? current.data.events.map((item) => item.event_id === event.event_id ? event : item)
          : [event, ...current.data.events];
        return { ...current, data: { ...current.data, events } };
      }),
      () => setScreen((current) => current.kind === "ready" ? { ...current, refreshError: true } : current),
    );
  }, [screen.kind]);

  async function handleLogin(username: string, password: string) {
    await login(username, password);
    const data = await loadDashboard();
    setScreen({ kind: "ready", data, refreshError: false });
  }

  async function handleLogout() {
    await logout();
    setScreen({ kind: "signed-out" });
  }

  switch (screen.kind) {
    case "checking":
      return <main className="login-shell"><InlineLoading description="Connecting to local API" /></main>;
    case "signed-out":
      return <Login onLogin={handleLogin} />;
    case "ready":
      return <>{screen.refreshError ? <InlineNotification className="refresh-warning" kind="warning" title="Live refresh interrupted" subtitle="Showing the last confirmed local state. Retrying automatically." hideCloseButton /> : null}<SupervisorDashboard data={screen.data} onDataChange={(data) => { dataRevision.current += 1; setScreen({ kind: "ready", data, refreshError: false }); }} onLogout={handleLogout} /></>;
    case "error":
      return <main className="login-shell"><Tile className="login-panel"><h1>Local API unavailable</h1><InlineNotification kind="error" title="Connection failed" subtitle={screen.message} hideCloseButton /><Button onClick={() => window.location.reload()}>Retry connection</Button></Tile></main>;
  }
}

const container = document.getElementById("root");
if (container === null) throw new Error("Missing root element");
createRoot(container).render(<Theme theme="white"><App /></Theme>);
