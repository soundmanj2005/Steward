# Steward phone app (Android)

A small Android app that opens **your own** Steward server. Your data stays on your server;
the app only remembers your server's address and keeps you signed in.

It is built with [Capacitor](https://capacitorjs.com). The app shows a start page where you type
your server's address, then opens Steward's normal phone screens from your server, so the app is
always as up to date as your server.

## Install it on your phone

1. On your phone, open the newest APK: from the latest `android-v…` release on the repository's
   Releases page, or the `Steward.apk` file you were sent.
2. Tap **Steward.apk**. If Android says the browser or Files app isn't allowed to install apps,
   tap **Settings**, turn on **Allow from this source**, then go back.
3. Tap **Install**, then **Open**.
4. Type the address you use in a browser to open Steward, for example `http://192.168.1.50:8090`,
   and tap **Connect**. Your phone must be on your home Wi-Fi (or Tailscale) for this.
5. Sign in with your usual username and password (and code, if two-step sign-in is on).

Next time you open the app it goes straight to Steward. To use a different server, open the round
profile button at the top right and tap **Change server**.

### Using it away from home

Don't open Steward's port on your router. Instead, either:

- **Tailscale** (free, easiest): install Tailscale on the Unraid server and on the phone, sign in
  to both with the same account, then in the app tap **Change server** and add your server's
  Tailscale address, such as `http://unraid:8090` or `http://100.x.y.z:8090`.
- **A reverse proxy with HTTPS** (Nginx Proxy Manager, SWAG, Cloudflare Tunnel): add its
  `https://` address the same way.

Plain `http://` is only accepted for home-network and Tailscale addresses (10.x, 172.16-31.x,
192.168.x, 100.64-127.x, `.local`, `.ts.net` and one-word names like `unraid`). Any other address
must start with `https://`, so your password is never sent unencrypted over the internet.

The app tries each saved address in order and opens the first that answers, so you can keep both
the home address and the away address.

### Signing out a lost phone

In Steward on any device: **Profile > Signed-in devices**, then **Sign out** next to the phone.
Each phone, browser and the app has its own sign-in, so the others stay signed in.

## Building it yourself

GitHub Actions builds the app on every change to `mobile/` (see `.github/workflows/android.yml`).
Each run keeps `Steward.apk` as a download on the run's page; on `main` it is also published as a
release when the signing key secrets are set.

To build on your own computer you need Node.js 24 or newer and Android Studio (2026.1 or newer),
then:

```
cd mobile
npm ci
npx cap sync android
npx cap open android
```

Android Studio opens the project; press **Run** with your phone plugged in (USB debugging on), or
use **Build > Build App Bundle(s) / APK(s) > Build APK(s)**.

### Signing

Android only installs an update over the old app when both are signed with the same key. CI signs
release builds with the key in two repository secrets:

- `ANDROID_KEYSTORE_BASE64`: the `.jks` keystore file, base64-encoded
- `ANDROID_KEYSTORE_PASSWORD`: its password (also the key's password); the key alias is `steward`

Keep a backup of the keystore and password. If they're lost, the next version has to be installed
after uninstalling the old app (which signs you out on that phone).

## How it fits together

- `www/index.html` is the start page: server address, saved addresses, connection check
  (`/healthz`). It runs at `http://localhost` inside the app.
- `capacitor.config.json` lets the app open any server address (`allowNavigation: ["*"]`), allows
  plain `http://` for home networks (`cleartext`), and adds `StewardApp` to the browser's user
  agent so Steward can show **Change server** and name the device in Signed-in devices.
- Sign-in is Steward's normal sign-in page and cookie. Every sign-in is its own session, so the
  phone can be signed out on its own.

Not yet in the app: downloading files (CSV exports and backups), fingerprint or face unlock, and
bill notifications. iPhone needs a Mac (or a cloud Mac build) and an Apple developer account.
