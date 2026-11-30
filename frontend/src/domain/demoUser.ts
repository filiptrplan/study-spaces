/* "Set user ID" on Profile (guest and demo mode): the chosen user id is kept in
   a cookie the backend reads before the device's own account. A cookie rather
   than a header so the events stream sends it too. Without it, guest mode gives
   each device its own random account. */

const COOKIE = 'demo_user_id';
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const isUserId = (value: string) => UUID_PATTERN.test(value.trim());

/** A random v4 UUID; also works outside a secure context (plain http on a LAN). */
export function randomUserId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join(
    '',
  );
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function demoUserId(): string | undefined {
  const match = document.cookie.match(/(?:^|;\s*)demo_user_id=([^;]+)/);
  return match && isUserId(match[1]) ? match[1] : undefined;
}

/** Become another user: every later request (and the events stream) uses this id. */
export function setDemoUserId(id: string) {
  document.cookie = `${COOKIE}=${id.trim().toLowerCase()}; Path=/; Max-Age=31536000; SameSite=Lax`;
}

/** Back to this device's own account (guest mode) or the shared demo user. */
export function clearDemoUserId() {
  document.cookie = `${COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}
