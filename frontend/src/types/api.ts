/**
 * Định nghĩa kiểu dữ liệu chuẩn giao tiếp với FastAPI Smart Home Backend
 * Tuyệt đối tuân thủ hợp đồng API thực tế, không tự suy diễn trạng thái phần cứng.
 */

export type DataSourceMode = 'live' | 'simulation';

export type SensorType = 'temperature' | 'humidity' | 'motion' | 'light';

export type HistoryInterval = 'raw' | '1m' | '5m' | '1h' | '1d';

export type ControlTarget = 'fan' | 'light';

export type ControlAction = 'turn_on' | 'turn_off';

/** Chế độ điều khiển đèn trên ESP32: tự động theo cảm biến chuyển động hoặc thủ công. */
export type LightControlMode = 'auto' | 'manual';

/**
 * POST /api/v1/auth/login & POST /api/v1/auth/refresh response
 */
export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

/**
 * GET /api/v1/users/me response
 */
export interface UserProfile {
  id?: string | number;
  email: string;
  role?: 'admin' | 'user' | string;
  username?: string;
  full_name?: string;
  is_active?: boolean;
  created_at?: string;
}

/**
 * GET /api/v1/devices response item
 */
export interface DeviceItem {
  id: string;
  gateway_id: string;
  name: string;
  kind: string;
  is_online: boolean;
  last_seen_at: string | null;
  fan_state?: boolean | null;
  light_state?: boolean | null;
}

/**
 * GET /api/v1/sensors/latest & GET /api/v1/sensors/history response item
 */
export interface SensorReading {
  time: string;
  device_id: string;
  sensor_type: SensorType;
  value: number;
}

/**
 * Tham số truy vấn GET /api/v1/sensors/history
 */
export interface SensorHistoryQuery {
  type: SensorType;
  start_time: number; // Unix timestamp in seconds
  end_time: number;   // Unix timestamp in seconds
  interval: HistoryInterval;
  device_id?: string;
}

/**
 * GET /api/v1/alerts?limit=100 response item & WebSocket alert payload
 */
export interface AlertItem {
  id?: string | number;
  device_id?: string;
  gateway_id?: string;
  sensor_type?: SensorType | string;
  alert_type?: string;
  severity?: 'info' | 'warning' | 'critical' | string;
  message: string;
  value?: number;
  threshold?: number;
  created_at?: string;
  timestamp?: string;
  time?: string;
}

/**
 * POST /api/v1/devices/{device_id}/control request body
 */
export interface DeviceControlRequest {
  action: ControlAction;
  target: ControlTarget;
}

/**
 * POST /api/v1/devices/{device_id}/control response (HTTP 202 Accepted)
 */
export interface DeviceControlResponse {
  status?: string;
  command_id?: string;
  message?: string;
  detail?: string;
  device_id?: string;
  target?: ControlTarget;
  action?: ControlAction;
}

/** POST /api/v1/devices/{device_id}/light-mode request body. */
export interface DeviceLightModeRequest {
  mode: LightControlMode;
}

/** POST /api/v1/devices/{device_id}/light-mode response body. */
export interface DeviceLightModeResponse {
  status?: string;
  command_id?: string;
  message?: string;
  detail?: string;
  device_id?: string;
  mode?: LightControlMode;
}

/**
 * Tách biệt rõ ràng giữa:
 * 1. Trạng thái lệnh mong muốn (Desired Command State - gửi từ UI lên API/MQTT)
 * 2. Trạng thái thiết bị đã xác nhận từ Modbus read-back hoặc ESP32 state ACK.
 */
export type CommandDispatchStatus =
  | 'idle'
  | 'sending'
  | 'queued_202'
  | 'confirmed'
  | 'failed'
  | 'timed_out'
  | 'error_401'
  | 'error_404'
  | 'error_409'
  | 'error_503'
  | 'error_network';

export interface TargetControlState {
  device_id: string;
  target: ControlTarget;
  /** Trạng thái lệnh mong muốn cuối cùng mà người dùng đã chọn */
  desiredAction: ControlAction | null;
  /** Trạng thái gửi lệnh tới API/MQTT */
  dispatchStatus: CommandDispatchStatus;
  /** HTTP status code trả về gần nhất (VD: 202, 401, 404, 503) */
  httpStatus: number | null;
  /** Thông điệp mô tả rõ ràng cho người dùng */
  statusMessage: string;
  /** Thời điểm gửi lệnh gần nhất */
  lastCommandSentAt: string | null;
  commandId?: string | null;
  /**
   * Trạng thái phần cứng thực tế đã xác nhận:
   * Trạng thái thực tế do gateway đọc lại hoặc ESP32 báo qua state ACK.
   */
  confirmedHardwareState: 'on' | 'off' | 'unknown';
}

/** Trạng thái lệnh chọn chế độ đèn trong phiên dashboard hiện tại. */
export interface LightModeControlState {
  device_id: string;
  /** Chế độ đã được backend nhận để publish MQTT (không phải ACK phần cứng). */
  selectedMode: LightControlMode;
  requestedMode: LightControlMode | null;
  dispatchStatus: CommandDispatchStatus;
  httpStatus: number | null;
  statusMessage: string;
  lastCommandSentAt: string | null;
  commandId?: string | null;
}

/**
 * WebSocket Telemetry payload
 */
export interface WsTelemetryPayload {
  device_id: string;
  gateway_id: string;
  timestamp: string;
  values: Partial<Record<SensorType | 'illuminance', number>>;
  actuators?: Partial<Record<ControlTarget, boolean>>;
  command_id?: string;
  command_status?: 'confirmed' | 'failed';
  command_error?: string;
  mode?: LightControlMode;
  auto_mode?: boolean;
}

export interface WsCommandStatusPayload {
  id: string;
  device_id: string;
  status: 'confirmed' | 'failed' | 'timed_out';
  error?: string | null;
}

export interface WsDeviceStatusPayload {
  device_id: string;
  is_online: boolean;
  last_seen_at: string | null;
}

export interface WsTelemetryEvent {
  event: 'telemetry';
  data: WsTelemetryPayload;
}

export interface WsAlertEvent {
  event: 'alert';
  data: AlertItem;
}

export type WsIncomingEvent = WsTelemetryEvent | WsAlertEvent | Record<string, unknown>;

export type WsConnectionStatus =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'auth_failed';
