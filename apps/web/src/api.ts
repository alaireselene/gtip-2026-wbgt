import { z } from "zod";

const monitoringSchema = z.object({
  camera: z.string(),
  status: z.enum(["live", "offline", "unavailable"]),
});

const supervisorSchema = z.object({ username: z.string() });
const deliverySchema = z.object({
  schema_version: z.literal("1"),
  state: z.enum(["pending", "retrying", "delivered", "action_required", "healthy", "idle"]),
  attempt_count: z.number().int(),
  last_attempt_at: z.string().nullable(),
  delivered_at: z.string().nullable(),
  next_attempt_at: z.string().nullable(),
  last_error: z.string().nullable(),
  last_status_code: z.number().int().nullable(),
});
const eventSchema = z.object({
  schema_version: z.literal("1"),
  event_id: z.string(),
  event_type: z.enum(["fall", "heat"]),
  source_id: z.string(),
  observed_at: z.string(),
  state: z.enum(["candidate", "model_confirmed", "active", "acknowledged", "resolved"]),
  acknowledged_by: z.string().nullable(),
  acknowledged_at: z.string().nullable(),
  snapshot_available: z.boolean(),
  model_version: z.string().nullable(),
  model_checksum: z.string().nullable(),
  confirmation_latency_seconds: z.number().nullable(),
  track_ref: z.string().nullable(),
  delivery: deliverySchema,
});

const deviceSchema = z.object({
  device_id: z.string(),
  kind: z.literal("camera"),
  status: z.enum(["live", "offline", "unavailable", "connecting", "stale", "stopped"]),
  last_frame_at: z.string().nullable(),
  frame_age_seconds: z.number().nullable(),
  reconnect_attempts: z.number().int(),
  model_version: z.string().nullable(),
  model_checksum: z.string().nullable(),
});

const publicSettingsSchema = z.object({
  site_id: z.string(),
  camera_path: z.string(),
  snapshot_retention_days: z.number().int(),
  heat_screening: z.enum(["estimated_outdoor", "sensor_required"]),
  heat_workload: z.string(),
  heat_acclimatization: z.string(),
  heat_clothing: z.string(),
  notification_delivery: z.enum(["enabled", "disabled"]),
});

const heatSchema = z.object({
  schema_version: z.literal("1"),
  status: z.enum(["available", "unknown"]),
  risk: z.enum(["unknown", "caution", "high"]),
  reason: z.string(),
  evaluated_at: z.string(),
  estimated_wbgt_c: z.number().nullable(),
  weighted_wbgt_c: z.number().nullable(),
  weighting_coverage_minutes: z.number(),
  action_limit_c: z.number().nullable(),
  model_version: z.string(),
  rule_version: z.string(),
  estimate: z.boolean(),
  uncertainty: z.string(),
  controls: z.string(),
  weather: z.object({
    source: z.string(),
    observed_at: z.string(),
    latitude: z.number(),
    longitude: z.number(),
    temperature_c: z.number(),
    relative_humidity_percent: z.number(),
    surface_pressure_hpa: z.number(),
    wind_speed_m_s: z.number(),
    shortwave_radiation_w_m2: z.number(),
    direct_radiation_w_m2: z.number(),
    direct_normal_irradiance_w_m2: z.number(),
  }).nullable(),
  measurement: z.object({
    source_id: z.string(),
    observed_at: z.string(),
    calibrated_at: z.string().nullable(),
    natural_wet_bulb_c: z.number(),
    globe_temperature_c: z.number(),
    dry_bulb_c: z.number(),
    relative_humidity_percent: z.number().nullable(),
  }).nullable(),
});

const eventStreamSchema = z.object({
  schema_version: z.literal("1"),
  change_type: z.enum(["created", "acknowledged"]),
  event: eventSchema,
});

export type Monitoring = z.infer<typeof monitoringSchema>;
export type Supervisor = z.infer<typeof supervisorSchema>;
export type AlertEvent = z.infer<typeof eventSchema>;
export type Device = z.infer<typeof deviceSchema>;
export type PublicSettings = z.infer<typeof publicSettingsSchema>;
export type Delivery = z.infer<typeof deliverySchema>;
export type HeatScreening = z.infer<typeof heatSchema>;

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`/api${path}`, { credentials: "include", ...init });
  if (!response.ok) throw new ApiError(response.status, "Request failed");
  return response;
}

export async function login(username: string, password: string): Promise<void> {
  await request("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export async function getSupervisor(): Promise<Supervisor> {
  const response = await request("/auth/me");
  return supervisorSchema.parse(await response.json());
}

export async function getMonitoring(): Promise<Monitoring> {
  const response = await request("/monitoring");
  return monitoringSchema.parse(await response.json());
}

export async function getEvents(): Promise<readonly AlertEvent[]> {
  const response = await request("/events");
  return z.array(eventSchema).parse(await response.json());
}

export async function getDevices(): Promise<readonly Device[]> {
  const response = await request("/devices");
  return z.array(deviceSchema).parse(await response.json());
}

export async function getPublicSettings(): Promise<PublicSettings> {
  const response = await request("/settings");
  return publicSettingsSchema.parse(await response.json());
}

export async function getDelivery(): Promise<Delivery> {
  const response = await request("/delivery");
  return deliverySchema.parse(await response.json());
}

export async function getHeatScreening(): Promise<HeatScreening> {
  const response = await request("/heat");
  return heatSchema.parse(await response.json());
}

export function openEventStream(
  onEvent: (event: AlertEvent) => void,
  onError: () => void,
): () => void {
  const source = new EventSource("/api/event-stream", { withCredentials: true });
  source.addEventListener("event-state", (message) => {
    try {
      const payload = eventStreamSchema.parse(JSON.parse((message as MessageEvent<string>).data));
      onEvent(payload.event);
    } catch {
      onError();
    }
  });
  source.onerror = onError;
  return () => source.close();
}

export async function acknowledgeEvent(eventId: string): Promise<AlertEvent> {
  const response = await request(`/events/${encodeURIComponent(eventId)}/acknowledge`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken() },
  });
  return eventSchema.parse(await response.json());
}

export async function retryEventDelivery(eventId: string): Promise<Delivery> {
  const response = await request(`/events/${encodeURIComponent(eventId)}/delivery/retry`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken() },
  });
  return deliverySchema.parse(await response.json());
}

export async function logout(): Promise<void> {
  await request("/auth/logout", {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken() },
  });
}

function csrfToken(): string {
  const cookie = document.cookie.split("; ").find((entry) => entry.startsWith("wbgt_csrf="));
  return cookie?.split("=")[1] ?? "";
}
