import { Capacitor } from "@capacitor/core";

// Must equal appId in capacitor.config.ts: the Android intent filter
// (docs/BUILD_APK.md) registers it as the deep-link scheme.
export const APP_URL_SCHEME = "com.yourname.sportpredict";

// Where Supabase sends the user back after Google sign-in in the native app.
// Must be allowed in Supabase → Authentication → URL Configuration.
export const NATIVE_AUTH_CALLBACK = `${APP_URL_SCHEME}://auth/callback`;

/** True inside the Capacitor Android/iOS shell, false on the web. */
export function isNativeApp(): boolean {
  return Capacitor.isNativePlatform();
}
