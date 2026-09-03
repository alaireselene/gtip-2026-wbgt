import { useEffect, useMemo, useRef, useState } from "react";
import { CheckmarkFilled, Logout, Notification, UserAvatarFilled, WarningAltFilled } from "@carbon/icons-react";
import {
  Button,
  DataTable,
  Header,
  HeaderGlobalBar,
  HeaderGlobalAction,
  HeaderName,
  HeaderPanel,
  InlineLoading,
  InlineNotification,
  Select,
  SelectItem,
  Switcher,
  SwitcherItem,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  Tile,
} from "@carbon/react";

import {
  acknowledgeEvent,
  type AlertEvent,
  type Device,
  type Delivery,
  type HeatScreening,
  type Monitoring,
  type PublicSettings,
  type Supervisor,
  retryEventDelivery,
} from "./api";
import { LivePreview } from "./live-preview";

export type DashboardData = {
  supervisor: Supervisor;
  monitoring: Monitoring;
  events: readonly AlertEvent[];
  devices: readonly Device[];
  settings: PublicSettings;
  delivery: Delivery;
  heat: HeatScreening;
};

type Page = "monitor" | "alerts" | "history" | "devices" | "settings";

const navigation: readonly { page: Page; label: string }[] = [
  { page: "monitor", label: "Monitor" },
  { page: "alerts", label: "Alerts" },
  { page: "history", label: "History" },
  { page: "devices", label: "Devices" },
  { page: "settings", label: "Settings" },
];

function useRoute(): { page: Page; detailId: string | undefined } {
  const parse = () => {
    const parts = window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    const requested = parts[0] as Page | undefined;
    const page = navigation.some((item) => item.page === requested) ? requested! : "monitor";
    return { page, detailId: (page === "alerts" || page === "devices") ? parts[1] : undefined };
  };
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const update = () => setRoute(parse());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

function statusTag(status: Monitoring["status"] | Device["status"]) {
  if (status === "live") return <Tag type="green"><CheckmarkFilled aria-hidden size={16} />Normal · Live</Tag>;
  if (status === "offline" || status === "stale" || status === "stopped" || status === "connecting") return <Tag type="gray"><WarningAltFilled aria-hidden size={16} />Warning · {status}</Tag>;
  return <Tag type="gray"><WarningAltFilled aria-hidden size={16} />Warning · Data unavailable</Tag>;
}

function eventLabel(event: AlertEvent) {
  return event.event_type === "fall" ? "Fall detected" : "Heat risk";
}

function EventTable({
  events,
  showActions = false,
  onAcknowledge,
}: {
  readonly events: readonly AlertEvent[];
  readonly showActions?: boolean;
  readonly onAcknowledge?: (event: AlertEvent, trigger: HTMLButtonElement) => void;
}) {
  const rows = events.map((event) => ({
    id: event.event_id,
    observed: new Date(event.observed_at).toLocaleString(),
    severity: event.state === "active" ? "Critical" : "Review",
    event: eventLabel(event),
    source: event.source_id,
    state: event.state.replace("_", " "),
  }));
  const headers = [
    { key: "observed", header: "Observed" },
    { key: "severity", header: "Severity" },
    { key: "event", header: "Event" },
    { key: "source", header: "Device" },
    { key: "state", header: "Acknowledgement" },
  ];

  if (events.length === 0) return <p className="empty-state">No local alerts recorded.</p>;

  return (
    <DataTable rows={rows} headers={headers} isSortable>
      {({ rows: tableRows, headers: tableHeaders, getHeaderProps, getRowProps, getTableProps }) => (
        <TableContainer>
          <Table {...getTableProps()}>
            <TableHead>
              <TableRow>
                {tableHeaders.map((header) => {
                  const headerProps = getHeaderProps({ header });
                  return (
                    <TableHeader
                      {...headerProps}
                      isSortable={headerProps.isSortable ?? false}
                      key={header.key}
                    >
                      {header.header}
                    </TableHeader>
                  );
                })}
                {showActions ? <TableHeader>Action</TableHeader> : null}
              </TableRow>
            </TableHead>
            <TableBody>
              {tableRows.map((row) => {
                const event = events.find((item) => item.event_id === row.id)!;
                return (
                  <TableRow {...getRowProps({ row })} key={row.id}>
                    {row.cells.map((cell) => (
                      <TableCell key={cell.id}>
                        {cell.info.header === "severity" ? (
                          <Tag type={cell.value === "Critical" ? "red" : "gray"}><WarningAltFilled aria-hidden size={16} />{cell.value}</Tag>
                        ) : cell.info.header === "state" ? (
                          <Tag type={cell.value === "active" ? "red" : "gray"}>{cell.value === "active" ? <WarningAltFilled aria-hidden size={16} /> : <CheckmarkFilled aria-hidden size={16} />}{cell.value}</Tag>
                        ) : cell.value}
                      </TableCell>
                    ))}
                    {showActions ? (
                      <TableCell>
                        <div className="row-actions">
                          <a href={`#/alerts/${event.event_id}`}>View details</a>
                          {event.state === "active" ? (
                            <Button kind="danger--tertiary" size="sm" onClick={(click) => onAcknowledge?.(event, click.currentTarget)}>Acknowledge</Button>
                          ) : null}
                        </div>
                      </TableCell>
                    ) : null}
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
      )}
    </DataTable>
  );
}

function AcknowledgeDialog({
  event,
  pending,
  error,
  onConfirm,
  onClose,
}: {
  readonly event: AlertEvent;
  readonly pending: boolean;
  readonly error: string;
  readonly onConfirm: () => void;
  readonly onClose: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLElement>(null);
  useEffect(() => cancelRef.current?.focus(), []);
  useEffect(() => {
    if (pending) dialogRef.current?.focus();
  }, [pending]);
  const handleKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape" && !pending) onClose();
    if (event.key !== "Tab") return;
    const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>("button:not(:disabled)") ?? []);
    if (focusable.length === 0) {
      event.preventDefault();
      dialogRef.current?.focus();
      return;
    }
    const first = focusable[0]!;
    const last = focusable.at(-1)!;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };
  return (
    <div className="dialog-backdrop">
      <section
        aria-describedby="acknowledge-description"
        aria-labelledby="acknowledge-title"
        aria-modal="true"
        className="acknowledge-dialog"
        onKeyDown={handleKeyDown}
        ref={dialogRef}
        role="alertdialog"
        tabIndex={-1}
      >
        <h2 id="acknowledge-title">Confirm physical-check acknowledgement</h2>
        <p id="acknowledge-description">
          Acknowledge {eventLabel(event).toLowerCase()} from {event.source_id}. This records your
          identity and time; it does not resolve the event.
        </p>
        {error ? <InlineNotification kind="error" title="Acknowledgement failed" subtitle={error} lowContrast hideCloseButton /> : null}
        <div className="dialog-actions">
          <Button kind="secondary" ref={cancelRef} onClick={onClose} disabled={pending}>Cancel</Button>
          <Button kind="danger" onClick={onConfirm} disabled={pending}>
            {pending ? "Acknowledging…" : "Confirm acknowledgement"}
          </Button>
        </div>
      </section>
    </div>
  );
}

function MonitorPage({ data, onRequestAcknowledge }: { readonly data: DashboardData; readonly onRequestAcknowledge: (event: AlertEvent, trigger: HTMLButtonElement) => void }) {
  const active = data.events.filter((event) => event.state === "active");
  const firstActive = active[0];
  const cameraDevice = data.devices.find(
    (device) => device.device_id === data.monitoring.camera,
  );
  const detection = cameraDevice?.status === "live" ? "on" : "error";
  const heatOk = data.heat.status === "available";
  const weather = data.heat.weather;
  const measurement = data.heat.measurement;
  const humidityPercent = weather
    ? weather.relative_humidity_percent
    : measurement?.relative_humidity_percent ?? null;
  const temperatureC = weather ? weather.temperature_c : measurement?.dry_bulb_c ?? null;
  return (
    <div className="monitor-shell">
      {firstActive ? (
        <div className="critical-alert">
          <InlineNotification
            kind="error"
            role="alert"
            title={`${active.length} immediate review ${active.length === 1 ? "alert" : "alerts"}`}
            subtitle="A human physical check is required. Notification delivery is not acknowledgement."
            hideCloseButton
          />
          <Button kind="danger" size="sm" onClick={(click) => onRequestAcknowledge(firstActive, click.currentTarget)}>
            Acknowledge first alert
          </Button>
        </div>
      ) : null}
      <div className="monitor-main">
        <LivePreview status={data.monitoring.status} camera={data.monitoring.camera} detection={detection} />
        <div className="monitor-info">
          <Tile className="heat-panel">
            <h2>Heat risk</h2>
            <p className="status-value">{heatOk ? "Environment OK" : "Environment error"}</p>
            <dl className="metric-list">
              <div><dt>Humidity</dt><dd>{humidityPercent === null ? "—" : `${humidityPercent.toFixed(0)} %`}</dd></div>
              <div><dt>Temp</dt><dd>{temperatureC === null ? "—" : `${temperatureC.toFixed(1)} °C`}</dd></div>
              <div><dt>Wind</dt><dd>{weather ? `${weather.wind_speed_m_s.toFixed(1)} m/s` : "—"}</dd></div>
              <div><dt>WBGT</dt><dd>{data.heat.estimated_wbgt_c === null ? "—" : `${data.heat.estimated_wbgt_c.toFixed(1)} °C`}</dd></div>
            </dl>
            <p className={`dot-badge ${heatOk ? "ok" : "error"}`}>
              <span aria-hidden="true" className="status-dot" />
              {heatOk ? "Data OK" : "Data error"}
            </p>
          </Tile>
          <Tile className="heat-panel alerts-pane">
            <h2>Live alerts</h2>
            {active.length === 0 ? (
              <p className="alerts-empty">No active alerts</p>
            ) : (
              <ul className="alert-list">
                {active.map((event) => (
                  <li key={event.event_id}>
                    <p className="alert-list-label">{eventLabel(event)}</p>
                    <time dateTime={event.observed_at}>{new Date(event.observed_at).toLocaleTimeString()}</time>
                    <Button kind="danger" size="sm" onClick={(click) => onRequestAcknowledge(event, click.currentTarget)}>
                      Acknowledge
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Tile>
        </div>
      </div>
    </div>
  );
}

function AlertsPage({ events, eventId, onRequestAcknowledge, onRetryDelivery }: { readonly events: readonly AlertEvent[]; readonly eventId: string | undefined; readonly onRequestAcknowledge: (event: AlertEvent, trigger: HTMLButtonElement) => void; readonly onRetryDelivery: (event: AlertEvent) => void }) {
  const selected = eventId ? events.find((event) => event.event_id === eventId) : undefined;
  if (eventId) {
    return (
      <>
        <a className="back-link" href="#/alerts">← Alert center</a>
        <h1>Alert detail</h1>
        {selected ? (
          <Tile className="detail-panel">
            <Tag type={selected.state === "active" ? "red" : "gray"}>{selected.state === "active" ? <WarningAltFilled aria-hidden size={16} /> : <CheckmarkFilled aria-hidden size={16} />}{selected.state === "active" ? "Critical · Immediate review required" : selected.state.replace("_", " ")}</Tag>
            <h2>{eventLabel(selected)}</h2>
            <dl className="detail-list">
              <div><dt>Event ID</dt><dd>{selected.event_id}</dd></div>
              <div><dt>Device</dt><dd>{selected.source_id}</dd></div>
              <div><dt>Observed</dt><dd><time dateTime={selected.observed_at}>{new Date(selected.observed_at).toLocaleString()}</time></dd></div>
              <div><dt>Acknowledgement</dt><dd>{selected.acknowledged_by ? `${selected.acknowledged_by} at ${new Date(selected.acknowledged_at!).toLocaleString()}` : "Not acknowledged"}</dd></div>
              <div><dt>Snapshot</dt><dd>{selected.snapshot_available ? <a href={`/api/events/${selected.event_id}/snapshot`} target="_blank" rel="noreferrer">View stored event snapshot</a> : "Not available for this event"}</dd></div>
              <div><dt>Model</dt><dd>{selected.model_version ?? "Not recorded"}</dd></div>
              <div><dt>Confirmation latency</dt><dd>{selected.confirmation_latency_seconds === null ? "Not recorded" : `${selected.confirmation_latency_seconds.toFixed(2)} seconds`}</dd></div>
              <div><dt>Delivery</dt><dd>{selected.delivery.state.replace("_", " ")} · {selected.delivery.attempt_count} attempts</dd></div>
            </dl>
            {selected.state === "active" ? <Button kind="danger" onClick={(click) => onRequestAcknowledge(selected, click.currentTarget)}>Acknowledge after physical check</Button> : null}
            {selected.delivery.state === "action_required" ? <Button kind="secondary" onClick={() => onRetryDelivery(selected)}>Retry notification delivery</Button> : null}
          </Tile>
        ) : <InlineNotification kind="warning" title="Alert not found" subtitle="Return to the alert center and select an available event." />}
      </>
    );
  }
  return <><h1>Alerts</h1><p>Persistent local notification center for active and acknowledged alerts.</p><EventTable events={events} showActions onAcknowledge={onRequestAcknowledge} /></>;
}

function HistoryPage({ events }: { readonly events: readonly AlertEvent[] }) {
  return <><h1>History</h1><p>Durable local event history, newest first.</p><EventTable events={events} /></>;
}

function DevicesPage({ devices, deviceId, delivery }: { readonly devices: readonly Device[]; readonly deviceId: string | undefined; readonly delivery: Delivery }) {
  const selected = deviceId ? devices.find((device) => device.device_id === deviceId) : undefined;
  if (deviceId) {
    return <><a className="back-link" href="#/devices">← Devices</a><h1>Device detail</h1>{selected ? <Tile className="detail-panel"><h2>{selected.device_id}</h2>{statusTag(selected.status)}<dl className="detail-list"><div><dt>Type</dt><dd>{selected.kind}</dd></div><div><dt>Frame age</dt><dd>{selected.frame_age_seconds === null ? "Unavailable" : `${selected.frame_age_seconds.toFixed(1)} seconds`}</dd></div><div><dt>Reconnect attempts</dt><dd>{selected.reconnect_attempts}</dd></div><div><dt>Model</dt><dd>{selected.model_version ?? "Unavailable"}</dd></div><div><dt>Environment source</dt><dd>Not configured</dd></div><div><dt>Delivery</dt><dd>{delivery.state.replace("_", " ")}</dd></div></dl></Tile> : <InlineNotification kind="warning" title="Device not found" subtitle="Return to the device list." />}</>;
  }
  return <><h1>Devices</h1><p>Health for the single configured pilot camera.</p><div className="card-grid">{devices.map((device) => <Tile key={device.device_id}><h2>{device.device_id}</h2>{statusTag(device.status)}<p><a href={`#/devices/${device.device_id}`}>View device details</a></p></Tile>)}</div></>;
}

function SettingsPage({ settings }: { readonly settings: PublicSettings }) {
  return <><h1>Settings</h1><p>Read-only deployment settings. Secrets are never returned to the browser.</p><Tile><dl className="detail-list"><div><dt>Site</dt><dd>{settings.site_id}</dd></div><div><dt>Camera</dt><dd>{settings.camera_path}</dd></div><div><dt>Snapshot retention</dt><dd>{settings.snapshot_retention_days} days</dd></div><div><dt>Heat screening</dt><dd>{settings.heat_screening.replaceAll("_", " ")}</dd></div><div><dt>Workload</dt><dd>{settings.heat_workload.replaceAll("_", " ")}</dd></div><div><dt>Acclimatization</dt><dd>{settings.heat_acclimatization}</dd></div><div><dt>Clothing</dt><dd>{settings.heat_clothing.replaceAll("_", " ")}</dd></div><div><dt>Notification delivery</dt><dd>{settings.notification_delivery}</dd></div></dl></Tile></>;
}

export function SupervisorDashboard({ data, onDataChange, onLogout }: { readonly data: DashboardData; readonly onDataChange: (data: DashboardData) => void; readonly onLogout: () => Promise<void> }) {
  const route = useRoute();
  const [menuOpen, setMenuOpen] = useState(false);
  const [dialog, setDialog] = useState<{ event: AlertEvent; trigger: HTMLButtonElement }>();
  const [ackPending, setAckPending] = useState(false);
  const [ackError, setAckError] = useState("");
  const activeCount = useMemo(() => data.events.filter((event) => event.state === "active").length, [data.events]);

  const requestAcknowledge = (event: AlertEvent, trigger: HTMLButtonElement) => {
    setAckError("");
    setDialog({ event, trigger });
  };
  const closeDialog = () => {
    const trigger = dialog?.trigger;
    setDialog(undefined);
    window.setTimeout(() => trigger?.focus(), 0);
  };
  const confirmAcknowledge = async () => {
    if (!dialog) return;
    setAckPending(true);
    setAckError("");
    try {
      const updated = await acknowledgeEvent(dialog.event.event_id);
      onDataChange({ ...data, events: data.events.map((event) => event.event_id === updated.event_id ? updated : event) });
      closeDialog();
    } catch {
      setAckError("The event remains active. Check the local API and retry.");
    } finally {
      setAckPending(false);
    }
  };
  const retryDelivery = async (event: AlertEvent) => {
    try {
      const delivery = await retryEventDelivery(event.event_id);
      onDataChange({ ...data, delivery, events: data.events.map((item) => item.event_id === event.event_id ? { ...item, delivery } : item) });
    } catch {
      onDataChange(data);
    }
  };

  return (
    <>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <Header aria-label="WBGT Field Pilot">
        <HeaderName href="#/monitor" prefix="WBGT">Field Pilot</HeaderName>
        <div className="site-switch header-site-switch">
          <Select
            id="site-switch"
            labelText="Site"
            hideLabel
            value={data.settings.site_id}
            onChange={() => undefined}
          >
            <SelectItem value={data.settings.site_id} text={data.settings.site_id} />
          </Select>
        </div>
        <HeaderGlobalBar>
          <HeaderGlobalAction aria-label={`${activeCount} unacknowledged alerts`} className="header-bell" tooltipAlignment="end" onClick={() => { window.location.hash = "/alerts"; }}>
            <Notification aria-hidden size={24} />
            <span className={`alert-count${activeCount === 0 ? " zero" : ""}`} aria-hidden="true">{activeCount}</span>
          </HeaderGlobalAction>
          <HeaderGlobalAction aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"} aria-expanded={menuOpen} isActive={menuOpen} tooltipAlignment="end" onClick={() => setMenuOpen((open) => !open)}>
            <UserAvatarFilled aria-hidden size={24} />
          </HeaderGlobalAction>
          <HeaderGlobalAction aria-label={`Sign out ${data.supervisor.username}`} tooltipAlignment="end" onClick={() => void onLogout()}>
            <Logout aria-hidden size={20} />
          </HeaderGlobalAction>
        </HeaderGlobalBar>
        <HeaderPanel aria-label="Navigation menu" expanded={menuOpen}>
          <Switcher aria-label="Navigation menu">
            {navigation.map((item) => (
              <SwitcherItem
                key={item.page}
                href={`#/${item.page}`}
                aria-label={item.label}
                aria-current={route.page === item.page ? "page" : undefined}
                {...(route.page === item.page ? { className: "nav-current" } : {})}
                onClick={() => setMenuOpen(false)}
              >
                {item.label}
              </SwitcherItem>
            ))}
          </Switcher>
        </HeaderPanel>
      </Header>
      <main className="dashboard" id="main-content" tabIndex={-1}>
        <div aria-live="polite" className="sr-only">{activeCount} unacknowledged alerts</div>
        {route.page === "monitor" ? <MonitorPage data={data} onRequestAcknowledge={requestAcknowledge} /> : null}
        {route.page === "alerts" ? <AlertsPage events={data.events} eventId={route.detailId} onRequestAcknowledge={requestAcknowledge} onRetryDelivery={(event) => void retryDelivery(event)} /> : null}
        {route.page === "history" ? <HistoryPage events={data.events} /> : null}
        {route.page === "devices" ? <DevicesPage devices={data.devices} deviceId={route.detailId} delivery={data.delivery} /> : null}
        {route.page === "settings" ? <SettingsPage settings={data.settings} /> : null}
      </main>
      {dialog ? <AcknowledgeDialog event={dialog.event} pending={ackPending} error={ackError} onConfirm={() => void confirmAcknowledge()} onClose={closeDialog} /> : null}
    </>
  );
}

export function DashboardRefreshing() {
  return <div className="refresh-status" role="status"><InlineLoading description="Refreshing local state" /></div>;
}
