import { TokenStore } from './tokenStore';

export const MAX_SESSION_AGE_MS = 30 * 60 * 1000;

export interface SessionExpiryOptions {
  maxAgeMs?: number;
  now?: () => number;
  setTimeoutFn?: (handler: () => void, timeout: number) => ReturnType<typeof setTimeout>;
  clearTimeoutFn?: (handle: ReturnType<typeof setTimeout>) => void;
}

export class SessionExpiryMonitor {
  private readonly maxAgeMs: number;
  private readonly now: () => number;
  private readonly setTimeoutFn: NonNullable<SessionExpiryOptions['setTimeoutFn']>;
  private readonly clearTimeoutFn: NonNullable<SessionExpiryOptions['clearTimeoutFn']>;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly tokenStore: TokenStore,
    private readonly onExpired: (reason: string) => void,
    options: SessionExpiryOptions = {}
  ) {
    this.maxAgeMs = options.maxAgeMs ?? MAX_SESSION_AGE_MS;
    this.now = options.now ?? Date.now;
    this.setTimeoutFn =
      options.setTimeoutFn ??
      ((handler, timeout) => globalThis.setTimeout(handler, timeout));
    this.clearTimeoutFn =
      options.clearTimeoutFn ??
      ((handle) => globalThis.clearTimeout(handle));
  }

  public start(): void {
    if (this.timer !== null) return;
    this.check();
  }

  public check(): void {
    if (!this.tokenStore.hasTokens()) {
      this.stop();
      return;
    }

    const sessionStartedAt = this.tokenStore.getSessionStartedAt();
    if (sessionStartedAt === null) {
      this.expire('Không xác định được thời điểm đăng nhập. Vui lòng đăng nhập lại.');
      return;
    }

    const remainingMs = this.maxAgeMs - (this.now() - sessionStartedAt);
    if (remainingMs <= 0) {
      this.expire('Phiên đăng nhập đã hết thời hạn 30 phút. Vui lòng đăng nhập lại.');
      return;
    }

    if (this.timer !== null) return;
    this.timer = this.setTimeoutFn(() => {
      this.timer = null;
      this.check();
    }, remainingMs);
  }

  public stop(): void {
    if (this.timer === null) return;
    this.clearTimeoutFn(this.timer);
    this.timer = null;
  }

  private expire(reason: string): void {
    this.stop();
    this.onExpired(reason);
  }
}
